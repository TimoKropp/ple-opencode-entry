# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Stdio MCP server exposing task container tools via `taskbridge.Relay`.

opencode runs in the serve container and uses these MCP tools (`shell`,
`read_file`, `write_file`, `edit_file`) to interact with the task container over
`TASK_RELAY_URL`. (Copy of the PLE sample agy-gemini's task_mcp.py, plus the
cost and time stop below.)

Cost and time stop: serve.py writes the running cost to `BUDGET_STATE` after
every model step; time counts from `BUDGET_T0`. From the soft limit every tool
result gets a note to finish and answer; from the hard limit every tool call is
refused with a message to answer now.
"""

from __future__ import annotations

import base64
import collections
import contextlib
from concurrent import futures
import json
import os
import posixpath
import re
import sys
import threading
import time
from typing import Any
import urllib.request

# taskbridge.py sits beside this file, a folder python -I leaves off sys.path.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import taskbridge  # pylint: disable=g-import-not-at-top,g-bad-import-order
import code_archive  # pylint: disable=g-import-not-at-top  # code_archive

RELAY = os.environ["TASK_RELAY_URL"]


def _num(name: str) -> float:
  try:
    return float(os.environ.get(name) or 0)
  except ValueError:
    return 0.0


BUDGET_STATE = os.environ.get("BUDGET_STATE", "")
T0 = _num("BUDGET_T0") or time.time()
SOFT_USD, HARD_USD = _num("BUDGET_SOFT_USD"), _num("BUDGET_HARD_USD")
SOFT_SEC, HARD_SEC = _num("BUDGET_SOFT_SEC"), _num("BUDGET_HARD_SEC")
SOFT_NOTE = (
    "<budget>{why}. Stop exploring and verifying: write or complete the"
    " deliverables now with what you have, then give your final answer. Tools"
    " are switched off at {hard}.</budget>"
)
HARD_NOTE = (
    "Budget exhausted ({why}); tools are switched off. Do not call any more"
    " tools. Give your final answer now: say which deliverables you wrote and"
    " what is unfinished."
)
WORKDIR = os.environ.get("TASK_WORKDIR", "/")
# Skill-script runs are appended to SKILL_LOG (one JSON line each); while a
# skill in REQUIRED_SKILLS has no run yet, tool results carry a reminder.
SKILL_LOG = os.environ.get("SKILL_LOG", "")
SKILL_SCRIPTS = {
    "orient": "orientation-check", "signcheck": "sign-check",
    "symcheck": "symbolic-check", "units": "si-units",
}
REQUIRED_SKILLS = [
    s for s in os.environ.get("REQUIRED_SKILLS", "").split(",") if s.strip()
]
REMIND_EVERY = int(_num("SKILL_REMIND_EVERY") or 20)
SKILL_RE = re.compile(
    r"(?:^|[/\s])(orient|signcheck|symcheck|units)\.py\b([^\n;&|]*)"
)
# Calls that only show usage, a template or the unit list are no check.
NO_CHECK_ARGS = {"", "-h", "--help", "help", "template", "list"}
SKILL_NOTE = (
    "<checks>Required checks not run yet: {missing}. Before you write the final"
    " deliverables, load each skill and run its script with task_shell on your"
    " actual numbers; fix what it finds.</checks>"
)
_calls = 0
MAX_TEXT = 40_000
MAX_IMAGE = 5 << 20
IMAGE_MAGIC = {
    b"\x89PNG": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"GIF8": "image/gif",
    b"RIFF": "image/webp",
}
# the relay is local: skip any HTTP proxy
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# write_file and edit_file take turns, so concurrent edits cannot undo each
# other
_files = threading.Lock()


def _schema(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
  """Builds a JSON Schema object definition for an MCP tool.

  Args:
    props: Mapping of property names to JSON Schema definitions.
    required: List of required property names.

  Returns:
    A JSON Schema dictionary of type `object`.
  """
  return {"type": "object", "properties": props, "required": required}


TOOLS = [
    {
        "name": "shell",
        "description": (
            "Run a bash command in the task's Linux container (no internet)"
            " and return its exit code and output. Every call starts in"
            f" {WORKDIR}; a cd does not carry over. Use it to inspect files,"
            " run python3 and other installed tools, and check your"
            " deliverables."
        ),
        "inputSchema": _schema(
            {
                "command": {"type": "string"},
                "timeout_sec": {
                    "type": "integer",
                    "description": "default 600, at most 600",
                },
            },
            ["command"],
        ),
    },
    {
        "name": "read_file",
        "description": (
            "Read a file from the task container: text comes back with line"
            " numbers, png/jpeg/gif/webp images come back as images. Use offset"
            " and limit to page through long files."
        ),
        "inputSchema": _schema(
            {
                "path": {"type": "string"},
                "offset": {
                    "type": "integer",
                    "description": "first line to return, from 1",
                },
                "limit": {
                    "type": "integer",
                    "description": "number of lines (default 2000)",
                },
            },
            ["path"],
        ),
    },
    {
        "name": "write_file",
        "description": (
            "Write a text file in the task container, replacing it if it exists"
            " and creating its parent directories. To change an existing file,"
            " use edit_file: overwriting an existing file of 8 kB or more is"
            " refused once per file."
        ),
        "inputSchema": _schema(
            {"path": {"type": "string"}, "content": {"type": "string"}},
            ["path", "content"],
        ),
    },
    {
        "name": "edit_file",
        "description": (
            "Replace text in a file in the task container. old_text must appear"
            " exactly once, unless replace_all is true."
        ),
        "inputSchema": _schema(
            {
                "path": {"type": "string"},
                "old_text": {"type": "string"},
                "new_text": {"type": "string"},
                "replace_all": {"type": "boolean"},
            },
            ["path", "old_text", "new_text"],
        ),
    },
]


def relay(route: str, **fields: Any) -> dict[str, Any]:
  """Posts a JSON request to the local taskbridge relay.

  Args:
    route: Relay endpoint route (`exec`, `read_file`, or `write_file`).
    **fields: JSON payload fields to include in the request body.

  Returns:
    The parsed JSON response dictionary from the relay.
  """
  req = urllib.request.Request(
      f"{RELAY}/{route}",
      data=json.dumps(fields).encode(),
      method="POST",
      headers={"Content-Type": "application/json"},
  )
  with OPENER.open(req, timeout=900) as resp:
    return json.loads(resp.read())


def resolve(path: str) -> str:
  """Resolves `path` against `WORKDIR` and normalizes it.

  Args:
    path: Absolute or workdir-relative container path.

  Returns:
    The normalized absolute POSIX path in the container.
  """
  return posixpath.normpath(
      path if path.startswith("/") else posixpath.join(WORKDIR, path)
  )


def clip(content: str) -> str:
  """Truncates `content` in the middle if it exceeds `MAX_TEXT` characters.

  Args:
    content: Text string to clip.

  Returns:
    The original string if within `MAX_TEXT`, or a middle-truncated string.
  """
  if len(content) <= MAX_TEXT:
    return content
  return (
      content[: MAX_TEXT // 2]
      + f"\n[... {len(content) - MAX_TEXT} characters cut ...]\n"
      + content[-MAX_TEXT // 2 :]
  )


def read_bytes(path: str) -> bytes:
  """Reads the full contents of `path` from the task container via the relay.

  Args:
    path: Absolute path inside the task container.

  Returns:
    Raw file bytes.

  Raises:
    ValueError: If the file cannot be read or exceeds the 10 MB read limit.
  """
  r = relay("read_file", path=path)
  if not r.get("ok"):
    raise ValueError(r.get("error") or f"could not read {path}")
  if r.get("truncated"):
    raise ValueError(
        f"{path} is {r.get('size')} bytes, over the 10 MB a read returns; work"
        " on it with shell"
    )
  return base64.b64decode(r["content_b64"])


def write_bytes(path: str, data: bytes) -> int:
  """Writes `data` to `path` in the task container via the relay.

  Args:
    path: Absolute path inside the task container.
    data: Raw bytes to write.

  Returns:
    The number of bytes written.

  Raises:
    ValueError: If the relay reports a write failure.
  """
  r = relay(
      "write_file",
      path=path,
      content_b64=base64.b64encode(data).decode(),
      append=False,
  )
  if not r.get("ok"):
    raise ValueError(r.get("error") or f"could not write {path}")
  return r.get("size", len(data))


def text(message: str) -> list[dict[str, Any]]:
  """Wraps `message` in an MCP text content block list.

  Args:
    message: Text content to return from a tool call.

  Returns:
    A single-element list containing the MCP text content block.
  """
  return [{"type": "text", "text": message}]


def shell(command: str, timeout_sec: int = 600) -> list[dict[str, Any]]:
  """Runs a bash command in the task container and formats the output for MCP.

  Args:
    command: Bash command string to execute.
    timeout_sec: Maximum execution time in seconds (up to `MAX_TIMEOUT_SEC`).

  Returns:
    An MCP content list with the command's exit code and clipped output.

  Raises:
    ValueError: If the relay rejects the `exec` request.
  """
  started = time.time()
  r = relay(
      "exec",
      command=command,
      timeout_sec=taskbridge.positive_int(
          timeout_sec, taskbridge.MAX_TIMEOUT_SEC, taskbridge.MAX_TIMEOUT_SEC
      ),
  )
  if not r.get("ok", True):
    raise ValueError(r.get("error"))
  notes = " (timed out)" if r.get("timed_out") else ""
  notes += " (output cut)" if r.get("truncated") else ""
  log_skill_runs(command, r.get("exit_code"))
  took = time.time() - started
  notes += f" took {took:.0f} s"
  if took >= SLOW_SEC:
    notes += (
        f" (slow: the container has {CPU_NOTE}; vectorize with numpy instead of"
        " Python loops, build matrices once and reuse them, time one case before"
        " looping over many, keep commands under about 2 min)"
    )
  notes += time_left_note()
  notes += repeated_output_note(command, r.get("output") or "")
  return text(
      f"exit_code={r.get('exit_code')}{notes}\n{clip(r.get('output') or '')}"
  )


REPEAT_LINES = 5  # identical leading output lines that count as a repeat
_outputs: list[tuple[str, tuple[str, ...]]] = []  # (command, leading lines)
_repeat_notes = 0


def repeated_output_note(command: str, output: str) -> str:
  """Notes when an output starts like the output of an earlier, different command.

  The usual cause: a script imports a module that runs its whole computation
  at import time, so every new script silently recomputes earlier results.
  """
  global _repeat_notes
  lines = tuple(l.strip() for l in output.splitlines() if l.strip())[:REPEAT_LINES]
  if len(lines) < REPEAT_LINES or sum(map(len, lines)) < 120:
    return ""
  earlier = next((c for c, h in _outputs if h == lines and c != command), None)
  _outputs.append((command, lines))
  if earlier is None or _repeat_notes >= 5:
    return ""
  _repeat_notes += 1
  return (
      f"\n<repeat>This output starts with the same {REPEAT_LINES} lines as the"
      f" output of an earlier command ({earlier[:80]!r}): an imported module"
      " probably runs its computation at import time, so it is recomputed on"
      " every run. Put module work under `if __name__ == \"__main__\":`, save"
      " expensive results to a file (json/npz/pickle) and load them.</repeat>"
  )


SLOW_SEC = _num("SHELL_SLOW_SEC") or 120
CPU_NOTE = os.environ.get("TASK_CPU_NOTE") or "few CPUs"
_time_marks_done: set[float] = set()


def time_left_note() -> str:
  """Once each at 50% and 75% of the soft time limit: how much time is left."""
  if not SOFT_SEC:
    return ""
  used = time.time() - T0
  for mark in (0.75, 0.5):
    if used >= mark * SOFT_SEC and mark not in _time_marks_done:
      _time_marks_done.update(m for m in (0.5, 0.75) if m <= mark)
      return (
          f"\n<time>{used / 60:.0f} of {SOFT_SEC / 60:.0f} min used. If a"
          " deliverable is not written yet, write a complete first version of"
          " every deliverable now and refine afterwards.</time>"
      )
  return ""


def read_file(
    path: str, offset: int = 1, limit: int = 2000
) -> list[dict[str, Any]]:
  """Reads a text or image file from the task container.

  Args:
    path: Path to the file inside the task container.
    offset: 1-based starting line number for text files.
    limit: Maximum number of lines to return for text files.

  Returns:
    An MCP content list containing numbered text lines or base64 image data.
  """
  path = resolve(path)
  data = read_bytes(path)
  mime = next(
      (m for magic, m in IMAGE_MAGIC.items() if data.startswith(magic)), None
  )
  if mime and (mime != "image/webp" or data[8:12] == b"WEBP"):
    if len(data) > MAX_IMAGE:
      return text(
          f"{path} is a {len(data)}-byte image, too large to view; downscale it"
          " first"
      )
    return [
        {
            "type": "image",
            "data": base64.b64encode(data).decode(),
            "mimeType": mime,
        },
        {"type": "text", "text": f"{path} ({mime}, {len(data)} bytes)"},
    ]
  if b"\x00" in data[:8192]:
    return text(
        f"{path} is a binary file of {len(data)} bytes; inspect or convert it"
        " with shell commands"
    )
  lines = data.decode("utf-8", "replace").splitlines()
  start = taskbridge.positive_int(offset, 1)
  if not lines:
    return text(f"{path} is empty")
  if start > len(lines):
    return text(
        f"{path} has {len(lines)} line{'' if len(lines) == 1 else 's'}; offset"
        f" {start} is past the end"
    )
  shown = lines[start - 1 : start - 1 + taskbridge.positive_int(limit, 2000)]
  body = "\n".join(f"{n:6d}\t{line}" for n, line in enumerate(shown, start))
  more = (
      f"\n[lines {start}-{start + len(shown) - 1} of {len(lines)}]"
      if len(shown) < len(lines)
      else ""
  )
  return text(clip(body) + more)


def write_file(path: str, content: str) -> list[dict[str, Any]]:
  """Writes a UTF-8 text file to `path` in the task container.

  Args:
    path: Destination file path inside the task container.
    content: Text content to write.

  Returns:
    An MCP content list confirming the number of bytes written.
  """
  path = resolve(path)
  with _files:
    check_rewrite(path, content)
    return text(f"wrote {write_bytes(path, content.encode())} bytes to {path}")


REWRITE_MIN_BYTES = 8000  # smaller files may be rewritten freely
_rewrite_warned: set[str] = set()


def check_rewrite(path: str, content: str) -> None:
  """Refuses, once per file, to overwrite an existing file of 8 kB or more.

  Rewriting a whole file to change a few lines costs output tokens and time,
  and the copy stays in the conversation; task_edit_file changes only the
  lines that differ. A second write_file to the same path goes through, so a
  deliberate replacement costs one extra call.
  """
  if path in _rewrite_warned:
    return
  try:
    old = read_bytes(path)
  except Exception:  # pylint: disable=broad-exception-caught
    return  # new file
  if len(old) < REWRITE_MIN_BYTES:
    return
  _rewrite_warned.add(path)
  raise ValueError(
      f"not written: {path} already exists ({len(old) // 1000} kB). Change only"
      " the lines that differ with task_edit_file (one call per change; much"
      " cheaper and faster than rewriting the whole file). If you really need"
      " to replace the whole file, call task_write_file again for this path."
  )


def edit_file(
    path: str, old_text: str, new_text: str, replace_all: bool = False
) -> list[dict[str, Any]]:
  """Replaces `old_text` with `new_text` in a file inside the task container.

  Args:
    path: Target file path inside the task container.
    old_text: Existing substring to search for.
    new_text: Replacement string.
    replace_all: Whether to replace all occurrences instead of requiring one.

  Returns:
    An MCP content list reporting the number of replacements made.

  Raises:
    ValueError: If `old_text` is not found, or appears multiple times when
      `replace_all` is `False`.
  """
  path = resolve(path)
  with _files:
    current = read_bytes(path).decode("utf-8")
    count = current.count(old_text) if old_text else 0
    if count == 0:
      raise ValueError(f"old_text was not found in {path}")
    if count > 1 and not replace_all:
      raise ValueError(
          f"old_text appears {count} times in {path}; give more context or set"
          " replace_all"
      )
    write_bytes(
        path,
        current.replace(old_text, new_text, -1 if replace_all else 1).encode(),
    )
  return text(f"replaced {count if replace_all else 1} occurrence(s) in {path}")


HANDLERS = {
    "shell": shell,
    "read_file": read_file,
    "write_file": write_file,
    "edit_file": edit_file,
}
_out = threading.Lock()


def send(message: dict[str, Any]) -> None:
  """Writes a JSON-RPC message line to stdout under a lock.

  Args:
    message: JSON-RPC response dictionary.
  """
  with _out:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def log_skill_runs(command: str, exit_code: Any) -> None:
  """Appends the skill scripts `command` ran to SKILL_LOG.

  Exit codes 0 and 1 count as a run (1 = the check found problems); anything
  else (usage error, missing file) is logged with ok false.
  """
  if not SKILL_LOG:
    return
  found = set()
  for script, rest in SKILL_RE.findall(command):
    args = rest.split()
    if script not in SKILL_SCRIPTS or not args or args[0] in NO_CHECK_ARGS:
      continue
    if any(a in ("-h", "--help") for a in args):
      continue
    found.add(SKILL_SCRIPTS[script])
    if script == "symcheck" and "--units" in args:
      found.add("si-units")  # symcheck --units runs the SI unit check
  if not found:
    return
  with open(SKILL_LOG, "a") as f:
    for skill in sorted(found):
      f.write(json.dumps({
          "skill": skill, "exit_code": exit_code, "ok": exit_code in (0, 1),
          "sec": round(time.time() - T0, 1), "command": command[:300],
      }) + "\n")


def missing_skills() -> list[str]:
  """Required skills without a successful script run so far."""
  ran = set()
  try:
    with open(SKILL_LOG) as f:
      for line in f:
        with contextlib.suppress(ValueError):
          rec = json.loads(line)
          if rec.get("ok"):
            ran.add(rec.get("skill"))
  except OSError:
    pass
  return [s for s in REQUIRED_SKILLS if s not in ran]


def budget_stage() -> tuple[str, str]:
  """Returns ("ok" | "soft" | "hard", the reason) from the cost and time used."""
  usd = 0.0
  try:
    with open(BUDGET_STATE) as f:
      usd = float(json.load(f).get("usd") or 0)
  except (OSError, ValueError):
    pass
  sec = time.time() - T0
  for stage, lim_usd, lim_sec in (
      ("hard", HARD_USD, HARD_SEC),
      ("soft", SOFT_USD, SOFT_SEC),
  ):
    if lim_usd and usd >= lim_usd:
      return stage, f"${usd:.2f} spent of the ${HARD_USD:.2f} cost limit"
    if lim_sec and sec >= lim_sec:
      return stage, f"{sec / 60:.0f} min used of the {HARD_SEC / 60:.0f} min time limit"
  return "ok", ""


def archive_code(name: str, args: dict[str, Any]) -> None:  # code_archive
  """Passes written code files to code_archive (off unless CODE_ARCHIVE is set)."""
  if not code_archive.enabled():
    return
  try:
    if name in ("write_file", "edit_file"):
      code_archive.record(resolve(args.get("path", "")), name, read_bytes)
    elif name == "shell":
      code_archive.record_shell(args.get("command", ""), WORKDIR, read_bytes)
  except Exception as e:  # pylint: disable=broad-exception-caught
    print(f"code_archive: {e}", file=sys.stderr, flush=True)


def hard_text() -> str:
  parts = [f"${HARD_USD:.2f}"] if HARD_USD else []
  if HARD_SEC:
    parts.append(f"{HARD_SEC / 60:.0f} min")
  return " or ".join(parts) or "the limit"


def call(rid: Any, params: dict[str, Any]) -> None:
  """Executes a `tools/call` request and sends the JSON-RPC response.

  Args:
    rid: JSON-RPC request ID.
    params: Request `params` dictionary containing `name` and `arguments`.
  """
  name, args = params.get("name"), params.get("arguments") or {}
  try:
    if name not in HANDLERS:
      raise ValueError(f"unknown tool {name}")
    stage, why = budget_stage()
    if stage == "hard":
      print(f"budget: refused {name} ({why})", file=sys.stderr, flush=True)
      send({
          "jsonrpc": "2.0",
          "id": rid,
          "result": {"content": text(HARD_NOTE.format(why=why)), "isError": True},
      })
      return
    content = HANDLERS[name](**args)
    archive_code(name, args)  # code_archive
    stage, why = budget_stage()
    if stage == "soft":
      content = content + text(SOFT_NOTE.format(why=why, hard=hard_text()))
    global _calls
    _calls += 1
    writes = name in ("write_file", "edit_file")
    if REQUIRED_SKILLS and _calls >= REMIND_EVERY and (
        writes or _calls % REMIND_EVERY == 0):
      missing = missing_skills()
      if missing:
        content = content + text(SKILL_NOTE.format(missing=", ".join(missing)))
    send({
        "jsonrpc": "2.0",
        "id": rid,
        "result": {"content": content, "isError": False},
    })
  except Exception as exc:  # pylint: disable=broad-exception-caught
    message = (
        str(exc)
        if isinstance(exc, ValueError)
        else f"{type(exc).__name__}: {exc}"
    )
    send({
        "jsonrpc": "2.0",
        "id": rid,
        "result": {"content": text(f"error: {message}"), "isError": True},
    })


def error(rid: Any, code: int, message: str) -> None:
  """Sends a JSON-RPC error response to stdout.

  Args:
    rid: JSON-RPC request ID (or `None` if unknown).
    code: JSON-RPC numeric error code.
    message: Human-readable error message.
  """
  send(
      {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}
  )


def handle(pool: futures.ThreadPoolExecutor, req: Any) -> None:
  """Dispatches a single JSON-RPC message read from stdin.

  Executes `tools/call` in `pool` so long-running commands do not block
  subsequent requests. Ignores notifications and returns an Invalid Request
  error for non-dict messages.

  Args:
    pool: Thread pool executor for running tool calls concurrently.
    req: Parsed JSON-RPC request message.
  """
  if not isinstance(req, dict):
    error(None, -32600, "invalid request: not a JSON object")
    return
  rid, method = req.get("id"), req.get("method")
  if rid is None:
    return
  params = req.get("params") if isinstance(req.get("params"), dict) else {}
  if method == "initialize":
    version = params.get("protocolVersion", "2025-06-18")
    send({
        "jsonrpc": "2.0",
        "id": rid,
        "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "task", "version": "1"},
        },
    })
  elif method == "tools/list":
    send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
  elif method == "tools/call":
    pool.submit(call, rid, params)
  elif method == "ping":
    send({"jsonrpc": "2.0", "id": rid, "result": {}})
  else:
    error(rid, -32601, f"unknown method {method}")


def main() -> None:
  """Reads JSON-RPC lines from stdin and dispatches them until EOF."""
  pool = futures.ThreadPoolExecutor(4)
  for line in sys.stdin:
    if not line.strip():
      continue
    try:
      msg = json.loads(line)
    except ValueError:
      error(None, -32700, "parse error: not JSON")
      continue
    for req in msg if isinstance(msg, list) and msg else [msg]:
      handle(pool, req)


if __name__ == "__main__":
  main()
