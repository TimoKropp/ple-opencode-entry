# opencode: OpenCode CLI wrapper

Wraps [OpenCode](https://github.com/anomalyco/opencode) `1.19.6` (the `opencode-linux-x64`
npm package, sha512-checked) as a harness on `google-cloud/gemini-4-hydrogen` (since 2026-12-07; `variants/flash.yaml` runs it on
`gemini-3.8-flash` with `scripts/run_variant.sh flash`), next to
[`hermes`](../hermes/) (Hermes Agent wrapper) and our own loops. Structure after the PLE sample
`agy-gemini` (a CLI agent whose tools reach the task container through MCP); cost and time stop as
in `hermes`.

## How it works

For each task, `serve.py`:

1. Writes an `opencode.json` into a fresh home directory (`OPENCODE_CONFIG`, `HOME` and `XDG_*`
   point there):
   - the task model as a custom provider `task` with OpenCode's bundled
     `@ai-sdk/openai-compatible` on `MODEL_BASE_URL` (list prices as `cost`, 1M context,
     `MAX_OUTPUT_TOKENS` output);
   - OpenCode's built-in tools denied (`bash`, `read`, `edit`/`write`/`apply_patch`, `glob`, `grep`,
     `list`, `task`, `webfetch`, `websearch`, `codesearch`, `lsp`, `question`): they act on
     the serve container or need the internet, and a denied tool is hidden from the model.
     `todowrite` stays;
   - MCP: `task` = `task_mcp.py` (stdio) with `shell`, `read_file`, `write_file`, `edit_file` in the
     task container through `taskbridge.Relay` (the model sees `task_shell` etc.); each task MCP
     server as a remote server on the relay. Request timeout 900 s (OpenCode's default is 5 s);
   - no autoupdate, sharing, snapshots, formatters, LSP; `OPENCODE_DISABLE_*` for models.dev
     fetch, default plugins, Claude Code compatibility, external skills, project config.
2. Prepares the task container (`prepare_task`, ~20-40 s, before OpenCode starts):
   - installs the wheels from `task_requirements.txt` offline with `pip --no-index --no-deps`
     (`install.sh` downloads and sha256-checks them into `task_wheels/`; now: pandas 3.1.2, whose
     dependencies numpy and python-dateutil the container already has);
   - probes which Python packages import, and lists them (and the missing ones) in the preamble;
   - runs `task_tools/extract_docs.py`: every PDF, xlsx/xls, docx, DXF and IFC under the workdir
     is extracted once to text in `/tmp/doc_extract/<source>.txt` (PDF pages, spreadsheet rows
     with row numbers and a formula count, DXF units/layers/extents/texts/blocks/dimensions with
     coordinates, IFC product counts and one JSON line per element with property sets and
     opening hosts); the index goes into the preamble. Generic, nothing task-specific.
   - creates the project folder `/tmp/project` (with `results/`) and a `harness_paths.pth` in
     site-packages that puts `/tmp/project` and `/opt/harness/task/tools` on Python's path, so the
     model's own modules and `deliver` import from any directory (see "Project folder" below).
3. Runs `opencode run --format json --auto --model task/<model> "<preamble + instruction>"`. The
   preamble says where the task's files are, that only the `task_*` tools reach them, and how to
   work efficiently: longer code in `.py` files instead of `python3 -c`, `task_edit_file` instead of
   rewriting files, batched reads, the extracts instead of parsing originals again.
4. Reads the JSON events: `step_finish` (tokens per model step) for the cost ledger, `text` for the
   final message (the text after the last tool call).

## Skills

**Off by default** (`HARNESS_SKILLS: "0"` in `submission.yaml`; `1` turns skills, their upload and
the required-check gate back on). With skills off OpenCode gets no skill paths and the `skill` tool
is denied.

OpenCode's skill system is on, with the harness's own skills in `skills/` (`skills.paths`; external
`.claude`/`.agents` skill folders and URL skills stay off, the built-in `customize-opencode` skill is
hidden). The model sees each skill's name and description and loads the full `SKILL.md` with the
`skill` tool. At start `serve.py` copies `skills/` to the same absolute path in the task container
(`/opt/harness/src/skills`, in the background, ~3 s), so the scripts a skill names run there with
`task_shell`. To add a skill: a folder `skills/<name>/` with `SKILL.md` (front matter `name`,
`description`) and optional `scripts/`; no other change needed.

| Skill | What it does | Script |
|---|---|---|
| `orientation-check` | one orientation table from the drawings and documents (north, grid, face names, wind from/to, windward/leeward) before any direction-dependent calculation; pitfalls list | `orient.py`: DXF north/grid/units, DXF and PDF rendering to PNG (texts drawn with matplotlib, since bare containers have no fonts for ezdxf), PDF text positions, image EXIF/crop, compass bearing of a vector, which way a wall faces |
| `sign-check` | written sign convention; expected signs, force/moment equilibrium with direction words, reactions opposing loads | `signcheck.py check spec.json` |
| `symbolic-check` | formula equivalence (with missing-factor hint), solve, substitute, residual of an equation, diff/integrate/series | `symcheck.py`; sympy 1.14 and mpmath 1.3 wheels downloaded by `install.sh` (sha256-checked) and imported from the wheel files |
| `si-units` | values with units (SI and US customary), conversion, dimension of a formula, first inconsistent term | `units.py` (pure Python) |

`symcheck.py --units NAME=UNIT ...` runs the `si-units` check on a symbolic result. Skills must stay
general methods (the rules forbid task-specific answers or detecting tasks).

### Enforced checks

The skills listed in `REQUIRED_SKILLS` (default: all four) must have their script *run*, not only
be loaded. Three layers:

1. The preamble lists them as a required step before the deliverables are written (for tasks with
   calculations, directions, signs or units; simple file tasks need none); each skill
   description starts with "Required check (run its script)".
2. `task_mcp.py` records every `task_shell` command that runs `orient.py`, `signcheck.py`,
   `symcheck.py` or `units.py` (`symcheck.py --units` counts for `si-units`; calls with only `--help`, `template`, `list` or no
   arguments do not count) in `SKILL_LOG`, with
   the exit code (0 or 1 count as a run; 1 = the check found problems). While a required check has
   no run, from the 20th tool call on (`SKILL_REMIND_EVERY`) results of `task_write_file`/
   `task_edit_file` and every 20th tool call carry a reminder naming the missing checks.
3. Finish gate in `serve.py`: if OpenCode ends with a required check missing, the same session
   continues (`opencode run --session <id>`) with an instruction to run the missing checks and fix
   what they find, at most `GATE_ROUNDS` (2) times, only after at least `GATE_MIN_TOOL_CALLS` (15) tool calls and only while below the soft cost and time
   limits. The `budget:` log line shows `gate_rounds`, `skill_runs` (exit codes per skill) and
   `checks_missing`.

The model also receives images: `task_read_file` returns images as MCP image blocks, OpenCode
moves them into a user message for the OpenAI-compatible endpoint (`attachment` and image input
declared for the model). Checked against the endpoint with a rotated-arrow image.

## Runtime feedback

Every `task_shell` result ends its status line with `took N s`; from `SHELL_SLOW_SEC` (120 s) on it
adds a hint (the container's CPU count from the probe, vectorize with numpy, build matrices once,
time one case before looping). Once each at 50% and 75% of the soft time limit a `<time>` note says
how much time is used and to write a first version of every deliverable now. The preamble says the
same up front. Reason: in the second Hydrogen run (2026-12-07) the model's pure-Python finite-element
optimization scripts ran ~8 min each in the task container (4-CPU quota, numpy/BLAS pinned to 1 thread, so one process uses one core) (4 of 45 steps took ~33 min),
the deliverables were only written after 55 min, and the run reached the hard time limit (still
0.213).

### Reusable scripts

The preamble asks for importable modules without work at import time (`if __name__ ==
"__main__":`), saved results instead of recomputation, and, for parameter studies, building the
unchanged parts once (linear models: one sparse matrix per varied parameter, combined per case,
one factorization, all load cases in one solve). `task_mcp.py` adds a `<repeat>` note (at most 5
per run) when a command's output starts with the same 5 lines as the output of an earlier,
different command. Reason: in the second Hydrogen run every new script imported earlier scripts
that ran their full analysis at import (prototype model with a mesh study, then the whole
optimization), so even a 3-candidate check or a pure inspection took ~8 min.

## Project folder, parameters and deliverable helpers

From the analysis of the archived tool calls of 10 wind runs (2026-12-07): every run wrote about
2,300-3,600 lines of Python; about half of it formatted deliverables (Excel schedules, PDF
calculation); input values were retyped in many scripts (the mesh size 40+ times, the wind
factors 9 times each, one elevation with two different values); no script took arguments; 9 of
47 failed Python calls were `ModuleNotFoundError` for the model's own modules (wrong directory),
and 60 `sys.path` workarounds. So the preamble (when `prepare_task` set the folder up; otherwise
the older "reusable scripts" rule) asks for:

- all code in `/tmp/project`, importable from any directory (`.pth` file above);
- `params.py`: every input value once, with its source (document and page/sheet/cell, clause, or
  "assumption: why"); scripts import values from there instead of retyping them;
- modules with functions only, expensive results in `results/` (json/npz/pickle), one
  `make_<deliverable>.py` per deliverable;
- the helper module `task_tools/deliver.py` for tables and reports: `deliver.xlsx(path, {sheet:
  rows})` (DataFrame, list of dicts or list of lists; bold frozen header, column widths, number
  format, notes), `deliver.pdf(path, title, blocks)` / `deliver.docx(...)` (headings, text, tables
  with repeated header, images, monospaced text, page breaks, page numbers) and
  `deliver.summary(path)` (what an xlsx/pdf/docx/csv/dxf/json holds, to check a deliverable).
  Generic, nothing task-specific; `python3 -m deliver` prints the API.

## Code archive (switchable)

`HARNESS_CODE_ARCHIVE: "1"` in `submission.yaml` (default on; `"0"` = off) keeps the code the model
writes, for analysis: after every `task_write_file`/`task_edit_file`, and after a `task_shell` that
writes a code file with `>`/`tee` (e.g. `cat > x.py <<EOF`), `task_mcp.py` reads the file back and
`code_archive.py` appends each changed version of a `.py/.sh/.yaml/.toml` file (and `.json` up to
64 kB) to a JSONL file in the serve container, with time, tool, size, lines and lines
added/removed. At the end `serve.py` logs the final text of every file and its version history as
`harness: code: {...}` lines in the agent log (chunked below the 20,000-character log message
limit, at most 3 MB per run). `scripts/extract_code.py <run dir>` rebuilds the files under
`<run>/code/` at their task-container paths, plus `manifest.json` with the histories. To remove the
feature: delete `code_archive.py` and the lines marked `# code_archive` in `serve.py` and
`task_mcp.py`.

## Continue gate

If OpenCode ends without a final answer (no text after the last tool call: Gemini sometimes returns
an empty reply after a tool result, and OpenCode takes that as the end of the turn), `serve.py`
continues the same session (`opencode run --session <id>`) with "you stopped without a final
answer, continue and write every deliverable", up to `CONTINUE_ROUNDS` (3) times, not after the
hard limit. Seen on 2026-12-07: a run stopped this way at 1367 s / $1.10 with no deliverable
written (score 0). The `budget:` log line shows `continue_rounds`.

## Rewrite guard

`task_write_file` refuses, once per file, to overwrite an existing file of 8 kB or more and points to
`task_edit_file`; a second write to the same path goes through. The baseline run rewrote whole
scripts 5 times (besides 10 edits). Note for log analysis: at the relay level a `task_edit_file` call
shows up as `read_file` + `write_file` of the whole file, so repeated writes of the same file in
`opencode.txt` are mostly edits, not rewrites.

## Cost and time stop

| Where | What |
|---|---|
| `serve.py` | prices every `step_finish` (uncached and cache-write input, cached input, output + reasoning) and writes the total to `budget.json` |
| `task_mcp.py` | from the soft limit (`BUDGET_SOFT_USD` or `BUDGET_SOFT_SEC`) appends a `<budget>` note to every tool result; from the hard limit (`BUDGET_HARD_USD` or `BUDGET_HARD_SEC`) refuses every tool call, telling the model to answer now |
| `serve.py` watchdog | stops OpenCode `BUDGET_KILL_GRACE_SEC` after the hard limit |

Defaults as `hermes` and `claude-code`: $2.3/$2.7, 50/60 min, 300 s grace. The ledger (logged at the
end as `budget: {...}`) is also the usage report. Not counted: OpenCode's session-title call (one
short call per run); subagents are off (`task` denied), and compaction runs in the same session, so
its steps are counted.

| File | Purpose |
|---|---|
| `submission.yaml` | Model, build and serve commands, budget settings |
| `install.sh` | Downloads the pinned OpenCode binary (sha512 check), creates the Python venv |
| `serve.py` | Per-task config, runs `opencode run`, cost ledger, watchdog |
| `skills/` | The harness's skills (see above) |
| `task_mcp.py` | Stdio MCP server for the task container (copy of agy-gemini's, plus the budget stop) |
| `taskbridge.py` | Serve protocol and local HTTP relay (kit copy, do not edit) |

## Run

```bash
cd ~/ple && uv run python -m kit check ~/my-harness/harnesses/opencode --env-file ~/ple/local.env
uv run python eval/run.py ../my-harness/harnesses/opencode --env-file local.env --tasks wind-diaphragm-shear --no-export
```
