"""Code archive (optional; on with HARNESS_CODE_ARCHIVE=1): keeps the code the
model writes in the task container, for analysis after the run.

Self-contained so it can be removed: delete this file and the lines marked
`code_archive` in task_mcp.py and serve.py.

task_mcp.py calls `record()` after every task_write_file / task_edit_file and
`record_shell()` after every task_shell (files a command writes with `>` or
`tee`, e.g. `cat > x.py <<EOF`). Each changed version of a code file is
appended to the JSONL file named by CODE_ARCHIVE (in the serve container's
scratch directory) with its size, line count and lines added/removed.

serve.py calls `dump()` at the end: the final text of every archived file and
its version history go to the run log as `code: {...}` lines (chunked to fit
the log message limit). scripts/extract_code.py rebuilds the files from a run's
agent log.
"""
from __future__ import annotations

import difflib
import json
import os
import posixpath
import re
import threading
import time
from typing import Any, Callable

ENV = "CODE_ARCHIVE"  # JSONL path; unset = archive off
CODE_EXT = (".py", ".sh", ".json", ".yaml", ".yml", ".toml")
MAX_FILE = 300_000  # bytes; larger files (data, not code) are skipped
MAX_JSON = 64_000  # .json is code-like only when small (params, configs)
CHUNK = 12_000  # characters of file text per log line (JSON escaping grows it)
MAX_LINE = 18_000  # encoded characters per log line (the limit is 20,000)
MAX_DUMP = 3_000_000  # characters of file text logged per run
CD_RE = re.compile(r"\s*cd\s+['\"]?([^\s;&|'\"]+)['\"]?\s*&&")
REDIRECT_RE = re.compile(r"(?:>|\btee(?:\s+-a)?)\s*['\"]?([\w./~-]+\.(?:py|sh|json|ya?ml|toml))\b")

_lock = threading.Lock()
_last: dict[str, str] = {}


def enabled() -> bool:
  return bool(os.environ.get(ENV))


def _wanted(path: str, size: int) -> bool:
  if not path.endswith(CODE_EXT) or size > MAX_FILE:
    return False
  return not path.endswith(".json") or size <= MAX_JSON


def record(path: str, tool: str, read: Callable[[str], bytes]) -> None:
  """Archives the current text of `path` if it is a code file and changed."""
  if not enabled() or not path.endswith(CODE_EXT):
    return
  try:
    data = read(path)
  except Exception:  # pylint: disable=broad-exception-caught
    return
  if not _wanted(path, len(data)):
    return
  new = data.decode("utf-8", "replace")
  with _lock:
    old = _last.get(path)
    if old == new:
      return
    added = removed = 0
    if old is not None:
      for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0):
        if line.startswith("+") and not line.startswith("+++"):
          added += 1
        elif line.startswith("-") and not line.startswith("---"):
          removed += 1
    else:
      added = new.count("\n") + (not new.endswith("\n") and bool(new))
    _last[path] = new
    t0 = float(os.environ.get("BUDGET_T0") or time.time())
    rec = {
        "t": round(time.time() - t0, 1), "path": path, "tool": tool,
        "bytes": len(data), "lines": new.count("\n") + (not new.endswith("\n") and bool(new)),
        "added": added, "removed": removed, "text": new,
    }
    with open(os.environ[ENV], "a", encoding="utf-8") as f:
      f.write(json.dumps(rec) + "\n")


def record_shell(command: str, workdir: str, read: Callable[[str], bytes]) -> None:
  """Archives code files a shell command wrote by redirection or tee."""
  if not enabled():
    return
  cd = CD_RE.match(command)
  base = posixpath.join(workdir, cd.group(1)) if cd else workdir
  for target in dict.fromkeys(REDIRECT_RE.findall(command)):
    record(posixpath.normpath(posixpath.join(base, target)), "shell", read)


def _chunks(text: str) -> list[str]:
  """Splits text so each JSON-encoded part stays well below the log limit."""
  parts, i = [], 0
  while i < len(text):
    n = CHUNK
    while n > 500 and len(json.dumps(text[i:i + n])) > MAX_LINE:
      n //= 2
    parts.append(text[i:i + n])
    i += n
  return parts or [""]


async def dump(session: Any, path: str) -> None:
  """Logs the final text and version history of every archived file."""
  try:
    with open(path, encoding="utf-8") as f:
      recs = [json.loads(line) for line in f if line.strip()]
  except FileNotFoundError:
    recs = []
  files: dict[str, list[dict[str, Any]]] = {}
  for r in recs:
    files.setdefault(r["path"], []).append(r)
  total = 0
  for p, versions in files.items():
    final = versions[-1]["text"]
    history = [[v["t"], v["tool"], v["bytes"], v["lines"], v["added"], v["removed"]]
               for v in versions]
    if total + len(final) > MAX_DUMP:
      await session.log("code: " + json.dumps(
          {"path": p, "history": history, "skipped": "archive size limit"}))
      continue
    total += len(final)
    parts = _chunks(final)
    for i, part in enumerate(parts):
      head = {"path": p, "part": i + 1, "parts": len(parts)}
      if i == 0:
        head["history"] = history
      await session.log("code: " + json.dumps({**head, "text": part}))
  await session.log("code: " + json.dumps({
      "summary": {"files": len(files), "versions": len(recs), "chars": total,
                  "lines": sum(v[-1]["lines"] for v in files.values())}}))
