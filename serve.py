"""OpenCode harness: runs one `opencode run` process per task.

OpenCode runs in the serve container. Its own file and shell tools would act on
the serve container, so they are switched off (permission `deny`, which hides
them from the model) and the task container is reached through `task_mcp.py`, a
stdio MCP server whose `shell`, `read_file`, `write_file` and `edit_file` go
through `taskbridge.Relay`. The task's own MCP servers are added as remote MCP
servers on the relay.

The model is the task's OpenAI-compatible endpoint (`MODEL_BASE_URL`), defined
as a custom provider with OpenCode's bundled `@ai-sdk/openai-compatible`.
OpenCode's network features (model list fetch, updates, sharing, LSP downloads,
default plugins) are switched off; the serve container only reaches the model.

Cost and time stop: every `step_finish` event of `--format json` carries the
step's tokens; serve.py prices them, writes the running total to
`budget.json` (which task_mcp.py reads for the soft note and the hard refusal),
and stops OpenCode `BUDGET_KILL_GRACE_SEC` after the hard limit.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import pathlib
import shlex
import sys
import tempfile
import time
from typing import Any

import code_archive  # code_archive
import taskbridge

HERE = pathlib.Path(__file__).resolve().parent
OPENCODE = "/opt/harness/bin/opencode"
OPENCODE_VERSION = "1.19.6"  # as pinned in install.sh
STOP_BEFORE_SEC = 60
PROVIDER = "task"
KEY_ENV = "TASK_MODEL_API_KEY"
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
CONTEXT_TOKENS = int(os.environ.get("CONTEXT_TOKENS", "1048576"))
# MCP request timeout (OpenCode's default is 5 s); a shell command may take
# task_mcp.py's 600 s maximum plus the relay's overhead
MCP_TIMEOUT_MS = 900_000

# Cost and time stop (0 = off). At SOFT the task tools append a note to finish
# and answer, at HARD they refuse; KILL_GRACE_SEC after HARD (or after HARD_SEC)
# opencode is stopped. Cost is at list prices over all steps of the session.
SOFT_USD = float(os.environ.get("BUDGET_SOFT_USD", "2.3"))
HARD_USD = float(os.environ.get("BUDGET_HARD_USD", "2.7"))
SOFT_SEC = float(os.environ.get("BUDGET_SOFT_SEC", "3000"))
HARD_SEC = float(os.environ.get("BUDGET_HARD_SEC", "3600"))
KILL_GRACE_SEC = float(os.environ.get("BUDGET_KILL_GRACE_SEC", "300"))
# Skills are off unless HARNESS_SKILLS=1 (then also the required-check gate).
SKILLS_ON = os.environ.get("HARNESS_SKILLS", "0") == "1"
# Checking skills whose scripts must have run before OpenCode may finish. If
# one is missing when OpenCode ends, the same session is continued with an
# instruction to run it (up to GATE_ROUNDS times, not past the soft limits).
REQUIRED_SKILLS = [
    s.strip()
    for s in os.environ.get(
        "REQUIRED_SKILLS", "orientation-check,sign-check,symbolic-check,si-units"
    ).split(",")
    if s.strip() and SKILLS_ON
]
GATE_ROUNDS = int(os.environ.get("GATE_ROUNDS", "2"))
# If OpenCode ends without a final answer (the model's last reply after a tool
# result was empty), the same session is continued up to CONTINUE_ROUNDS times.
CONTINUE_ROUNDS = int(os.environ.get("CONTINUE_ROUNDS", "3"))
CONTINUE_MESSAGE = (
    "You stopped without a final answer and the task is not finished. Continue"
    " where you left off: complete the work and write every deliverable the"
    " task asks for, then give your final answer. Do not start over."
)
# The gate applies only after substantial work (simple tasks need no checks).
GATE_MIN_TOOL_CALLS = int(os.environ.get("GATE_MIN_TOOL_CALLS", "15"))
# list prices in USD per token (uncached input, cached input, output) by model
# id; Vertex AI global endpoint, introductory prices until 2026-12-31. A model
# not listed (and no BUDGET_PRICES) stops on time only.
# list prices (Gemini API pricing page, Standard tier, 2026-12-07): uncached input,
# cached input, output (incl. thinking) per token
PRICES = {
    "gemini-3.8-flash": "7.5e-7,7.5e-8,3.75e-6",
    "gemini-4-hydrogen": "1.5e-6,7.5e-8,7.5e-6",
}

# OpenCode's built-in tools, switched off: they act on the serve container or
# need the internet. todowrite (a list in OpenCode's own state) stays.
DENIED_TOOLS = [
    "bash", "edit", "read", "glob", "grep", "list", "task", "webfetch",
    "websearch", "codesearch", "lsp", "question", "external_directory",
]
# Skills shipped with the harness (skills/<name>/SKILL.md + scripts). OpenCode
# reads them here; serve.py copies the folder to the same absolute path in the
# task container, so the paths a skill names work with the task_* tools.
SKILLS_DIR = HERE / "skills"
# Prepared in the task container before OpenCode starts: the wheels listed in
# task_requirements.txt (downloaded by install.sh) are installed offline, the
# Python packages are probed, and every document is extracted to text once.
TASK_TOOLS = HERE / "task_tools"
TASK_WHEELS = HERE / "task_wheels"
TASK_DIR = "/opt/harness/task"
EXTRACT_DIR = "/tmp/doc_extract"
PROBE_PACKAGES = [
    "numpy", "scipy", "pandas", "sympy", "matplotlib", "openpyxl", "xlrd",
    "docx", "pymupdf", "pdfplumber", "pypdf", "ezdxf", "ifcopenshell", "shapely",
    "reportlab", "networkx", "PIL",
]
MAX_INDEX_CHARS = 8000
# Turns off what would reach the network or the serve container's files.
OPENCODE_ENV = {
    "OPENCODE_DISABLE_AUTOUPDATE": "1",
    "OPENCODE_DISABLE_MODELS_FETCH": "1",
    "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
    "OPENCODE_DISABLE_DEFAULT_PLUGINS": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE": "1",
    "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    "OPENCODE_DISABLE_EMBEDDED_WEB_UI": "1",
    "OPENCODE_EXPERIMENTAL_DISABLE_FILEWATCHER": "1",
    "OPENCODE_PRINT_LOGS": "1",
    "OPENCODE_LOG_LEVEL": "WARN",
}

PREAMBLE = """\
Your environment: the task's files and tools are in a separate task container, \
working directory `{workdir}`. Reach it only with the `task_*` tools \
(`task_shell`, `task_read_file`, `task_write_file`, `task_edit_file`); \
relative paths there are relative to `{workdir}`, and every deliverable must be \
written there. Your own working directory is not the task's and holds nothing \
of it. There is no internet access and no pip install. Work on your own until \
the task is done; nobody will answer questions.

Working efficiently (every tool call re-sends the whole conversation, so fewer \
and smaller calls are faster and cheaper):
- Put code longer than about 20 lines in a .py file (`task_write_file`) and run \
it with `task_shell` (`cd <dir> && python3 file.py`); do not paste long \
programs into `python3 -c`. Import everything you use. Run helper modules from \
the directory that holds them, so imports between your own files work.
- To change an existing file, use `task_edit_file` for the lines that differ; \
do not rewrite whole files.
- Batch independent reads into one `task_shell` command; print only what you \
need (grep, head, specific columns), not whole documents.
- Compute is limited (see the CPU count below) and every minute a script runs \
is lost for the task: vectorize with numpy/scipy instead of Python loops over \
elements or `DataFrame.iterrows`, build matrices once and reuse them (change \
only what differs between cases), time one case before looping over many, and \
prefer a short targeted search over brute force. Each `task_shell` result \
shows how long the command took.
{project}- In parameter studies, build everything that does not change between cases \
once. If the model is linear in the varied parameters (e.g. a stiffness per \
zone or member), precompute one sparse matrix per parameter and combine them \
per case: K = K0 + sum(p_i * K_i); factorize once per case (scipy splu) and \
solve all load cases together (one solve with a matrix of right-hand sides).
- Write a complete first version of every deliverable early, then refine it; \
a time or cost limit must never leave you with nothing written.
{prepared}{skills}
# Task

"""

# The project folder and the deliverable helpers (task_tools/deliver.py) are
# set up by prepare_task; REUSE_TEXT stands in if that fails.
PROJECT_DIR = "/tmp/project"
PROJECT_TEXT = """\
- Keep all your code in the project folder `{project_dir}` (created for you; \
Python finds modules there from any directory, so `import params` works \
everywhere):
  - `params.py`: every input value (from the documents, codes and standards, or \
your own assumptions) defined once, each with a comment giving its source \
(document and page/sheet/cell, clause, or "assumption: why"). Every script \
imports its values from there and never retypes them; a value that changes is \
changed there only.
  - modules with functions only (e.g. `model.py`); nothing runs at import time \
(put work under `if __name__ == "__main__":`).
  - `results/`: expensive results (solved models, optimization results) as \
json/npz/pickle that later scripts load instead of recomputing.
  - one `make_<deliverable>.py` per deliverable, writing into the working directory.
- For tables and reports use the harness module `deliver` (importable \
everywhere; `python3 -m deliver` prints its short API): \
`deliver.xlsx(path, {{sheet: rows or DataFrame}})`, `deliver.pdf(path, title, \
blocks)` and `deliver.docx(...)` with headings, text, tables and images, and \
`print(deliver.summary(path))` to check what a written file holds. Use \
openpyxl/reportlab directly only for what the helpers lack.
"""
REUSE_TEXT = """\
- Make your scripts reusable: a module you import must not compute anything \
at import time (put work under `if __name__ == "__main__":`), and expensive \
results (solved models, optimization results) go to a file (json/npz/pickle) \
that later scripts load instead of recomputing.
"""
# Code archive (code_archive.py): 1 = the code files the model writes go to the
# run log at the end (scripts/extract_code.py rebuilds them). Remove with
# code_archive.py and the lines marked `code_archive`.
CODE_ARCHIVE_ON = os.environ.get("HARNESS_CODE_ARCHIVE") == "1"  # code_archive

SKILLS_TEXT = """
Skills (listed in your instructions) hold checking methods and scripts; their \
files are in the task container at the paths the skill names, so run their \
scripts with `task_shell`.

Required checks for tasks with calculations, directions, signs or units: \
before you write the final deliverables, load and RUN the script of each of \
these skills on your actual results: {required}. Reading a skill is not \
enough; the harness records script runs and will send you back if one is \
missing. Fix whatever a check finds, then write the deliverables. Simple tasks \
without such results (e.g. creating or editing a file as instructed) need no \
checks: just do them.
"""


def prices() -> tuple[float, float, float] | None:
  """Returns the model's list prices per token, or None if unknown."""
  name = os.environ["MODEL_NAME"].removeprefix("google-cloud/")
  raw = os.environ.get("BUDGET_PRICES") or PRICES.get(name, "")
  try:
    p = tuple(float(x) for x in raw.split(","))
  except ValueError:
    return None
  return p if len(p) == 3 else None


def opencode_config(
    session: taskbridge.Session, relay: taskbridge.Relay, env: dict[str, str]
) -> dict[str, Any]:
  """Builds OpenCode's config for one task.

  Args:
    session: The active task session.
    relay: The local HTTP relay for the task container.
    env: Environment for task_mcp.py (relay URL, workdir, budget settings).

  Returns:
    The config dictionary, written as `opencode.json`.
  """
  model = os.environ["MODEL_NAME"]
  p = prices()
  entry: dict[str, Any] = {
      "name": model,
      "tool_call": True,
      "reasoning": True,
      # images from task_read_file reach the model (OpenCode moves them into a
      # user message for OpenAI-compatible endpoints)
      "attachment": True,
      "modalities": {"input": ["text", "image"], "output": ["text"]},
      "limit": {"context": CONTEXT_TOKENS, "output": MAX_OUTPUT_TOKENS},
  }
  if p:  # OpenCode's cost is per million tokens
    entry["cost"] = {"input": p[0] * 1e6, "cache_read": p[1] * 1e6, "output": p[2] * 1e6}
  mcp: dict[str, Any] = {
      "task": {
          "type": "local",
          "command": [sys.executable, str(HERE / "task_mcp.py")],
          "environment": env,
          "timeout": MCP_TIMEOUT_MS,
      }
  }
  for server in session.mcp_servers:
    mcp[server["name"]] = {
        "type": "remote",
        "url": relay.mcp_url(server["name"]),
        "oauth": False,
        "timeout": MCP_TIMEOUT_MS,
    }
  return {
      "$schema": "https://opencode.ai/config.json",
      "model": f"{PROVIDER}/{model}",
      "small_model": f"{PROVIDER}/{model}",
      "provider": {
          PROVIDER: {
              "npm": "@ai-sdk/openai-compatible",
              "name": "Task model",
              "options": {
                  "baseURL": os.environ["MODEL_BASE_URL"],
                  "apiKey": "{env:" + KEY_ENV + "}",
              },
              "models": {model: entry},
          }
      },
      "enabled_providers": [PROVIDER],
      "skills": {"paths": [str(SKILLS_DIR)] if SKILLS_ON else []},
      "permission": {
          **{tool: "deny" for tool in DENIED_TOOLS},
          # the built-in skill about configuring OpenCode itself is hidden
          "skill": (
              {"*": "allow", "customize-opencode": "deny"} if SKILLS_ON else "deny"
          ),
          "todowrite": "allow",
          "doom_loop": "allow",
      },
      "mcp": mcp,
      "autoupdate": False,
      "share": "disabled",
      "snapshot": False,
      "formatter": False,
      "lsp": False,
      "compaction": {"auto": True},
  }


def quiet_config_dir(home: pathlib.Path) -> None:
  """Keeps OpenCode from installing `@opencode-ai/plugin` from npm at startup.

  OpenCode installs that package (the plugin SDK) into each config directory in
  the background; in the serve container the egress proxy refuses the request.
  It skips the install when `node_modules` exists and `package.json` and
  `package-lock.json` already list the package. No plugins are used here, so
  the package itself is not needed.
  """
  cfg = home / "config" / "opencode"
  (cfg / "node_modules").mkdir(parents=True)
  dep = {"@opencode-ai/plugin": OPENCODE_VERSION}
  (cfg / "package.json").write_text(json.dumps({"dependencies": dep}))
  (cfg / "package-lock.json").write_text(
      json.dumps({"lockfileVersion": 3, "packages": {"": {"dependencies": dep}}})
  )


async def upload_skills(session: taskbridge.Session) -> None:
  """Copies the skills folder to the same absolute path in the task container.

  Runs in the background while OpenCode starts: small files first, the large
  wheels (sympy, ~7 MB, about a minute through the relay) last.
  """
  t = time.time()
  files = [p for p in SKILLS_DIR.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
  files.sort(key=lambda p: (p.stat().st_size, str(p)))
  try:
    for path in files:
      await session.write_file(str(path), path.read_bytes())
    await session.log(f"skills: {len(files)} files copied to {SKILLS_DIR} in the task container"
                      f" in {time.time() - t:.0f} s")
  except Exception as e:  # pylint: disable=broad-exception-caught
    await session.log(f"skills: copy to the task container failed: {e}")


async def prepare_task(session: taskbridge.Session) -> tuple[str, str, int | None]:
  """Prepares the task container and returns the preamble section about it.

  Installs the wheels from task_wheels/ offline (no dependencies are pulled;
  task_requirements.txt lists only what the container lacks), probes which
  Python packages import, and extracts every document under the workdir to
  text in EXTRACT_DIR. Creates the project folder PROJECT_DIR and puts it and
  the task tools (deliver.py) on Python's path with a .pth file. Returns the
  preamble section about the container, the project section, and the CPU count.
  Each step that fails is logged and left out.
  """
  t = time.time()
  parts = []
  cpus = None
  try:
    files = [p for p in TASK_TOOLS.glob("*.py")] + sorted(TASK_WHEELS.glob("*.whl"))
    for p in files:
      sub = "wheels" if p.suffix == ".whl" else "tools"
      await session.write_file(f"{TASK_DIR}/{sub}/{p.name}", p.read_bytes())
    wheels = [f"{TASK_DIR}/wheels/{p.name}" for p in files if p.suffix == ".whl"]
    if wheels:
      r = await session.exec(
          "python3 -m pip install --no-index --no-deps --quiet --root-user-action=ignore "
          + " ".join(wheels) + " 2>&1 | tail -3", timeout_sec=300)
      await session.log(f"prepare: installed {len(wheels)} wheel(s): {r.get('output', '').strip()[:300]}")
  except Exception as e:  # pylint: disable=broad-exception-caught
    await session.log(f"prepare: wheel install failed: {e}")
  project = REUSE_TEXT
  try:
    r = await session.exec(
        f"mkdir -p {PROJECT_DIR}/results && python3 -c 'import site; print(site.getsitepackages()[0])'",
        timeout_sec=60)
    site_dir = (r.get("output") or "").strip().splitlines()[-1]
    await session.write_file(f"{site_dir}/harness_paths.pth",
                             f"{TASK_DIR}/tools\n{PROJECT_DIR}\n".encode())
    r = await session.exec("cd / && python3 -c 'import deliver'", timeout_sec=60)
    if r.get("exit_code") == 0:
      project = PROJECT_TEXT.format(project_dir=PROJECT_DIR)
    else:
      await session.log(f"prepare: deliver import failed: {(r.get('output') or '')[-300:]}")
  except Exception as e:  # pylint: disable=broad-exception-caught
    await session.log(f"prepare: project folder failed: {e}")
  probe = (
      "import importlib, json\nout = {}\n"
      f"for m in {PROBE_PACKAGES!r}:\n"
      "  try:\n    mod = importlib.import_module(m)\n"
      "    out[m] = getattr(mod, '__version__', None) or getattr(mod, 'VersionBundle', 'yes')\n"
      "  except Exception:\n    out[m] = None\n"
      "import os\ncpus = len(os.sched_getaffinity(0))\n"
      "try:\n  q, per = open('/sys/fs/cgroup/cpu.max').read().split()[:2]\n"
      "  cpus = min(cpus, max(1, round(int(q) / int(per)))) if q != 'max' else cpus\n"
      "except Exception:\n  pass\nout['_cpus'] = cpus\n"
      "out['_threads'] = os.environ.get('OPENBLAS_NUM_THREADS') or os.environ.get('OMP_NUM_THREADS')\n"
      "print(json.dumps(out))\n"
  )
  try:
    r = await session.exec(f"python3 - <<'EOF'\n{probe}EOF", timeout_sec=120)
    found = json.loads((r.get("output") or "").strip().splitlines()[-1])
    cpus = found.pop("_cpus", None)
    threads = found.pop("_threads", None)
    have = ", ".join(f"{k} {v}" if isinstance(v, str) else k for k, v in found.items() if v)
    missing = ", ".join(k for k, v in found.items() if not v)
    parts.append(
        f"\nPython packages in the task container: {have}."
        + (f" Not available: {missing}." if missing else "")
        + (f" CPUs: {cpus}" + (f", numpy/BLAS limited to {threads} thread(s)" if threads else "")
           + " (one Python process uses one core; heavy pure-Python loops are slow)." if cpus else "")
        + "\n"
    )
  except Exception as e:  # pylint: disable=broad-exception-caught
    await session.log(f"prepare: package probe failed: {e}")
  try:
    r = await session.exec(
        f"python3 {TASK_DIR}/tools/extract_docs.py {shlex.quote(session.workdir)} {EXTRACT_DIR}",
        timeout_sec=300,
    )
    index = (r.get("output") or "").strip()
    if r.get("exit_code") == 0 and index.startswith("# 0 documents"):
      pass  # nothing to extract
    elif r.get("exit_code") == 0 and index:
      if len(index) > MAX_INDEX_CHARS:
        index = index[:MAX_INDEX_CHARS] + f"\n... (cut; full list in {EXTRACT_DIR}/INDEX.md)"
      parts.append(
          f"\nThe documents under the working directory were extracted to text once, "
          f"in `{EXTRACT_DIR}` (PDF pages, spreadsheet rows with row numbers, DXF "
          "layers/texts/blocks with coordinates, IFC elements with property sets). "
          "Search and read these extracts (`grep -n`, `sed -n`) instead of parsing "
          "the originals again; open an original only for what the extract lacks "
          "(drawing geometry, images, scanned pages). Index:\n\n" + index + "\n"
      )
    else:
      await session.log(f"prepare: extraction failed: {(r.get('output') or '')[-500:]}")
  except Exception as e:  # pylint: disable=broad-exception-caught
    await session.log(f"prepare: extraction failed: {e}")
  await session.log(f"prepare: done in {time.time() - t:.0f} s, cpus={cpus}")
  return "".join(parts), project, cpus


def budget_env(t0: float, state: pathlib.Path) -> dict[str, str]:
  """Returns the budget settings task_mcp.py reads."""
  return {
      "BUDGET_STATE": str(state),
      "BUDGET_T0": repr(t0),
      "BUDGET_SOFT_USD": str(SOFT_USD if prices() else 0),
      "BUDGET_HARD_USD": str(HARD_USD if prices() else 0),
      "BUDGET_SOFT_SEC": str(SOFT_SEC),
      "BUDGET_HARD_SEC": str(HARD_SEC),
  }


class Events:
  """Reads OpenCode's `--format json` events: cost ledger and final text."""

  def __init__(self, session: taskbridge.Session, state: pathlib.Path, t0: float):
    self.session, self.state, self.t0 = session, state, t0
    self.prices = prices()
    self.tail: list[str] = []
    self.session_id: str | None = None
    self.ledger: dict[str, Any] = {
        "steps": 0, "input": 0, "cache_read": 0, "cache_write": 0, "output": 0,
        "reasoning": 0, "usd": 0.0, "opencode_usd": 0.0, "tool_calls": 0,
        "elapsed_sec": 0.0, "soft_at": None, "hard_at": None, "errors": 0,
    }

  def _step(self, part: dict[str, Any]) -> None:
    t = part.get("tokens") or {}
    cache = t.get("cache") or {}
    n = {
        "input": t.get("input", 0), "output": t.get("output", 0),
        "reasoning": t.get("reasoning", 0), "cache_read": cache.get("read", 0),
        "cache_write": cache.get("write", 0),
    }
    n = {k: int(v) if isinstance(v, (int, float)) else 0 for k, v in n.items()}
    led = self.ledger
    led["steps"] += 1
    for k, v in n.items():
      led[k] += v
    if self.prices:
      p_in, p_cache, p_out = self.prices
      led["usd"] += ((n["input"] + n["cache_write"]) * p_in + n["cache_read"] * p_cache
                     + (n["output"] + n["reasoning"]) * p_out)
    if isinstance(part.get("cost"), (int, float)):
      led["opencode_usd"] += part["cost"]
    now = round(time.time() - self.t0, 1)
    led["elapsed_sec"] = now
    usd = round(led["usd"], 4)
    if led["soft_at"] is None and (
        (SOFT_USD and self.prices and usd >= SOFT_USD) or (SOFT_SEC and now >= SOFT_SEC)):
      led["soft_at"] = {"sec": now, "usd": usd}
    if led["hard_at"] is None and (
        (HARD_USD and self.prices and usd >= HARD_USD) or (HARD_SEC and now >= HARD_SEC)):
      led["hard_at"] = {"sec": now, "usd": usd}
    tmp = self.state.with_suffix(".tmp")
    tmp.write_text(json.dumps(led))
    tmp.replace(self.state)

  async def on_line(self, line: bytes) -> None:
    """Processes one line of OpenCode's JSON event stream."""
    try:
      event = json.loads(line)
    except ValueError:
      return
    if not isinstance(event, dict):
      return
    kind, part = event.get("type"), event.get("part") or {}
    if isinstance(event.get("sessionID"), str):
      self.session_id = event["sessionID"]
    if kind == "step_finish":
      self._step(part)
    elif kind == "tool_use":
      self.ledger["tool_calls"] += 1
      self.tail = []
    elif kind == "text" and isinstance(part.get("text"), str):
      self.tail.append(part["text"])
      self.session.final_message = (
          "\n".join(self.tail).strip() or self.session.final_message
      )
    elif kind == "error":
      self.ledger["errors"] += 1
      await self.session.log("opencode error: " + json.dumps(event.get("error"))[:2000])


async def watchdog(
    run: asyncio.Task, events: Events, t0: float, session: taskbridge.Session
) -> None:
  """Cancels `run` (which stops opencode) KILL_GRACE_SEC after the hard limit.

  The hard limit is HARD_SEC, or the time the ledger reached the hard cost
  limit, whichever comes first.
  """
  while not run.done():
    await asyncio.sleep(5)
    elapsed = time.time() - t0
    usd = events.ledger["usd"]
    if events.ledger["hard_at"] is None and events.prices and HARD_USD and usd >= HARD_USD:
      events.ledger["hard_at"] = {"sec": round(elapsed, 1), "usd": round(usd, 4)}
    hard = events.ledger["hard_at"] or {}
    limits = [s for s in (HARD_SEC, hard.get("sec")) if s]
    if limits and elapsed >= min(limits) + KILL_GRACE_SEC:
      await session.log(
          f"budget: opencode still running {KILL_GRACE_SEC:.0f} s after the hard"
          " limit; stopping it"
      )
      run.cancel()
      return


GATE_MESSAGE = """\
The harness found no script run for these required checks: {missing}. \
Do them now: load each skill, run its script with `task_shell` on the values \
in your deliverables (orientation table and direction-dependent values, signs \
and equilibrium, the key formulas, units). Fix the deliverables where a check \
finds a problem, then give your final answer again. Do not start over."""


def skill_runs(log: pathlib.Path) -> dict[str, list[Any]]:
  """Skill -> exit codes of its script runs, from task_mcp.py's SKILL_LOG."""
  runs: dict[str, list[Any]] = {}
  if log.exists():
    for line in log.read_text().splitlines():
      with contextlib.suppress(ValueError):
        rec = json.loads(line)
        runs.setdefault(rec.get("skill"), []).append(rec.get("exit_code"))
  return runs


def missing_checks(log: pathlib.Path) -> list[str]:
  ok = {
      s for s, codes in skill_runs(log).items() if any(c in (0, 1) for c in codes)
  }
  return [s for s in REQUIRED_SKILLS if s not in ok]


async def run_opencode(
    argv: list[str], session: taskbridge.Session, env: dict[str, str],
    work: pathlib.Path, events: "Events", t0: float,
) -> taskbridge.Finished:
  """Runs one `opencode run` under the budget watchdog."""
  run = asyncio.create_task(
      taskbridge.run_process(
          argv, session, env=env, cwd=str(work), on_line=events.on_line,
          stop_before_sec=STOP_BEFORE_SEC, log_prefix="opencode: ",
      )
  )
  guard = asyncio.create_task(watchdog(run, events, t0, session))
  try:
    return await run
  except asyncio.CancelledError:
    if asyncio.current_task().cancelling():  # the task itself was cancelled
      raise
    return taskbridge.Finished(-1, "stopped by the budget watchdog", True)
  finally:
    guard.cancel()
    with contextlib.suppress(asyncio.CancelledError):
      await guard


def gate_allowed(events: "Events", t0: float) -> bool:
  """Whether there is budget left for another round (below the soft limits)."""
  led = events.ledger
  if led["soft_at"] or led["hard_at"]:
    return False
  if SOFT_SEC and time.time() - t0 >= SOFT_SEC:
    return False
  return not (SOFT_USD and events.prices and led["usd"] >= SOFT_USD)


async def solve(session: taskbridge.Session) -> str:
  """Runs OpenCode on the task session and returns its final answer."""
  with tempfile.TemporaryDirectory(prefix="opencode-", ignore_cleanup_errors=True) as scratch:
    home = pathlib.Path(scratch)
    work = home / "work"
    work.mkdir()
    quiet_config_dir(home)
    state = home / "budget.json"
    skill_log = home / "skills.jsonl"
    t0 = time.time()
    uploader = (
        asyncio.create_task(upload_skills(session))
        if SKILLS_ON and SKILLS_DIR.is_dir() else None
    )
    prepared, project, cpus = await prepare_task(session)
    async with taskbridge.Relay(session) as relay:
      mcp_env = {
          "TASK_RELAY_URL": relay.url,
          "TASK_WORKDIR": session.workdir,
          "PYTHONPATH": str(HERE),
          "TASK_CPU_NOTE": f"{cpus} CPU" + ("s" if cpus != 1 else "") if cpus else "",
          "SKILL_LOG": str(skill_log),
          "REQUIRED_SKILLS": ",".join(REQUIRED_SKILLS),
          **budget_env(t0, state),
      }
      if CODE_ARCHIVE_ON:  # code_archive
        mcp_env[code_archive.ENV] = str(home / "code.jsonl")
      config = home / "opencode.json"
      config.write_text(json.dumps(opencode_config(session, relay, mcp_env), indent=2))
      env = {
          k: v
          for k, v in relay.env().items()
          if not k.startswith(("OPENAI_", "MODEL_", "ANTHROPIC_", "GEMINI_"))
      }
      env.update(
          OPENCODE_ENV,
          OPENCODE_CONFIG=str(config),
          HOME=str(home),
          XDG_CONFIG_HOME=str(home / "config"),
          XDG_DATA_HOME=str(home / "data"),
          XDG_CACHE_HOME=str(home / "cache"),
          XDG_STATE_HOME=str(home / "state"),
          NO_COLOR="1",
          TERM="dumb",
          **{KEY_ENV: os.environ.get("MODEL_API_KEY", "")},
      )
      message = (
          PREAMBLE.format(
              workdir=session.workdir,
              prepared=prepared,
              project=project,
              skills=SKILLS_TEXT.format(required=", ".join(REQUIRED_SKILLS) or "none")
              if SKILLS_ON else "",
          )
          + session.instruction
      )
      base = [
          OPENCODE, "run", "--format", "json", "--auto",
          "--model", f"{PROVIDER}/{os.environ['MODEL_NAME']}", "--dir", str(work),
      ]
      events = Events(session, state, t0)
      gates = continues = 0
      try:
        done = await run_opencode(base + [message], session, env, work, events, t0)
        while events.session_id is not None and not done.stopped:
          if not events.tail and continues < CONTINUE_ROUNDS:
            # the model ended its turn without a final answer (e.g. an empty
            # reply after a tool result): continue the same session
            if events.ledger["hard_at"]:
              break
            continues += 1
            await session.log(f"continue {continues}: opencode ended without a final answer")
            next_message = CONTINUE_MESSAGE
          elif REQUIRED_SKILLS and gates < GATE_ROUNDS:
            missing = missing_checks(skill_log)
            if not missing or events.ledger["tool_calls"] < GATE_MIN_TOOL_CALLS:
              break
            if not gate_allowed(events, t0):
              await session.log(f"gate: checks missing ({', '.join(missing)}), no budget left")
              break
            gates += 1
            await session.log(f"gate {gates}: checks missing: {', '.join(missing)}; continuing")
            next_message = GATE_MESSAGE.format(missing=", ".join(missing))
          else:
            break
          events.tail = []
          done = await run_opencode(
              base + ["--session", events.session_id, next_message],
              session, env, work, events, t0,
          )
      finally:
        runs, missing_end = skill_runs(skill_log), missing_checks(skill_log)
        if CODE_ARCHIVE_ON:  # code_archive
          try:
            await code_archive.dump(session, str(home / "code.jsonl"))
          except Exception as e:  # pylint: disable=broad-exception-caught
            await session.log(f"code archive: dump failed: {e}")
        if uploader is not None and not uploader.done():
          uploader.cancel()
          with contextlib.suppress(asyncio.CancelledError):
            await uploader
  led = events.ledger
  led["elapsed_sec"] = round(time.time() - t0, 1)
  summary = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in led.items()}
  summary["gate_rounds"] = gates
  summary["continue_rounds"] = continues
  summary["skill_runs"] = runs  # read before the scratch directory is removed
  summary["checks_missing"] = missing_end
  await session.log("budget: " + json.dumps(summary))
  if led["steps"]:
    await session.usage(
        os.environ["MODEL_NAME"],
        input_tokens=led["input"] + led["cache_read"] + led["cache_write"],
        output_tokens=led["output"] + led["reasoning"],
        cache_read_tokens=led["cache_read"],
    )
  return (
      session.final_message
      or f"opencode exited with code {done.code} without a final answer."
  )


if __name__ == "__main__":
  taskbridge.run(solve)
