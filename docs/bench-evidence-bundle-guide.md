# Reading a Bench Evidence Bundle

> Applies to the `bench-evidence-<YYYYMMDD-HHMM>.zip` downloaded from the dashboard's bench page
> via **“Download this run”** after a scheduled `dm-cron` run (main / release) finishes GAIA 165.
>
> Sample used for verification: `bench-evidence-20261130-0400.zip` (release, 2026-11-30, raw 105/165).
> Every field and command in this guide was run against that bundle.

This bundle answers four questions: **what ran, what score it got, which evidence backs each score
or error, and how to reproduce it.** It is not Nullius's live database and not a full container
snapshot. It is a curated, redacted snapshot that `archive.py` collects from the job directory and
`bundle.py` packs into a zip.

---

## 0. Three things to remember

1. **The zip root is the evidence root.** There is no `evidence/` level. After unzipping you see
   `summary.md`, `manifest.json`, `logs/`, `reports/`, and `repro/` directly.
2. **Read `summary.md` first, then `reports/board.json`, and only then open the two
   `trials.tar.gz` files for individual tasks.** Do not start by unpacking per-trial logs.
3. **The dashboard's `product` is not Nullius's `adjusted solve rate`.** Their denominators differ;
   see §6.

---

## 1. Download, verify, unpack

### 1.1 Where the file comes from

Pipeline order:

```text
nullius standard run gaia digitalmate ...
  → /root/dm-nightly/jobs/<target>/<job>/        raw job (kept on the server for 3 days)
  → archive.py                                  collect, redact, write manifest → evidence/
  → bundle.py                                   zip evidence/ as-is
  → GitHub Release asset                        agent-ci-infra/dashboard, tag bench-evidence-*
  → dashboard bench page, “Download this run”
```

The zip is named like `bench-evidence-20261130-0400.zip` and is about **0.5–0.6 GB** because the
default is the **full bundle**, including `repro/inputs.tar.gz` (task attachments + Bee/WorkSwarm
trajectories). A bundle built manually with `bundle.py --slim` is much smaller but omits that file.

If the zip is only a **few KB to a dozen KB**, the run was blocked before any task started
(for example, the 2026-11-30 main bundle is 6 KB). That is not a broken download. Check
`test status: blocked` in `summary.md`.

### 1.2 Verify

The dashboard's `runs.json` entry contains an `evidence` block:

```json
{
  "format": "zip",
  "bundle_url": "https://github.com/.../bench-evidence-20261130-0400.zip",
  "bundle_bytes": 619445644,
  "bundle_sha256": "……",
  "archive_run_id": "20261129T200001Z-..."
}
```

Compare before unpacking:

```bash
sha256sum bench-evidence-20261130-0400.zip
# must match bundle_sha256 in the dashboard entry
```

`manifest.json`'s `objects[].sha256` values verify **individual files inside the bundle**, not the
zip as a whole. The whole-zip hash appears only in the dashboard entry / release notes.

### 1.3 Unpack

```bash
mkdir -p ~/bench-evidence/20261130-0400
unzip -q bench-evidence-20261130-0400.zip -d ~/bench-evidence/20261130-0400
cd ~/bench-evidence/20261130-0400
ls
# layout.txt  manifest.json  summary.md  logs/  reports/  repro/
```

---

## 2. Decide in 30 seconds whether the run is usable

Check four values in order:

| Where | Field | How to read it |
| --- | --- | --- |
| `summary.md` | `test status` | `passed` / `failed` / `blocked` / `skipped` / `unknown` |
| `manifest.json` | `archive_status` | `complete` / `partial` / `failed`; gaps are in `missing[]` |
| `manifest.json` | `cases` | How many tasks actually have evidence; 165 UUIDs for a normal GAIA run |
| `reports/board.json` | `raw` / `product` / `buckets` | Scores and the PASS / ERROR / FAIL / NOT_RUN split |

**`test_status` and `archive_status` are different things.** The former is the test verdict; the
latter is archive completeness. `partial` archiving does not mean the test failed, and `passed`
does not mean every object uploaded successfully.

One command:

```bash
jq '{raw, product, buckets, fail, latency_ms}' reports/board.json
```

---

## 3. Directory map

```text
bench-evidence-20261130-0400/
├── layout.txt                         # one-page directory guide
├── summary.md                         # human-readable one-page result (read first)
├── manifest.json                      # archive manifest: identity, objects, sha256, gaps
├── logs/
│   ├── release-nullius.log            # nullius main-process stdout (stage=...)
│   ├── prepare-release.log            # source fetch, patch series, prepare
│   ├── driver-<pid>.log               # driver/shard process logs (possibly several)
│   ├── events.jsonl                   # job/trial event stream (feeds the live board)
│   ├── progress.jsonl                 # stage progress (plan/image/upstream/driver/install/units)
│   └── trials.tar.gz                  # per-trial logs: <uuid>/{agent,gateway,egress,relay}.log
├── reports/
│   ├── result.json                    # Nullius job-level counts (totals only; no solve rate)
│   ├── config.json                    # the job configuration actually used
│   ├── summary.json                   # dm-cron wrapper state: canary, command, counts, publish state
│   ├── board.json                     # dashboard v2 payload: raw/product/buckets/tasks[] (primary)
│   ├── digest.json                    # provenance summary: commit, patch series, image digest, model, tokens
│   ├── redaction-report.json          # redaction hit counts (never the values)
│   ├── trials.tar.gz                  # per-trial results: <uuid>/{result,score,reward,trajectory,trace,calls}
│   └── issues/
│       ├── index.json                 # draft issue index
│       └── exception-*.md             # drafts generated per exception signature (not filed issues)
└── repro/
    ├── README.md                      # manual reproduction instructions
    ├── command.sh                     # the exact command line
    ├── repro.json                     # machine-readable reproduction data
    ├── run-identity.json              # commit / ref / patch series / model / product env
    ├── run-config.json                # reserved field, usually {}
    ├── agent.json                     # agent catalogue definition
    ├── run.py / gateway.py / prepare.py   # adapter copies
    ├── failing-units.txt              # failed task ids, usable directly with --units
    └── inputs.tar.gz                  # task attachments + Bee/WorkSwarm trajectories (~0.5 GB)
```

> Both `trials.tar.gz` files use the **GAIA task UUID** as the top-level directory name, not the
> dashboard's `GAIA-VAL-...` id. See §5.2 for the mapping.

---

## 4. File-by-file reference

### 4.1 `summary.md`: read this page first

A human-readable summary containing:

- archive run id, source run id, source commit, ref, patch series path
- model / concurrency / per-task timeout
- time window (Asia/Shanghai)
- `test status`, raw, product
- agent exception types and counts
- tokens / cost
- number of cases and task inputs
- actual image digest and runtime status
- product environment variables
- draft issue count and reproduction status
- archive status reminder

It is generated when the archive is packed. **After upload, the authoritative state is
`manifest.json`.**

### 4.2 `manifest.json`: the bundle's identity card

Key fields:

| Field | Meaning |
| --- | --- |
| `schema` | `digitalmate.evidence-manifest/v1` |
| `run_id` | Archive-generated run id (UTC timestamp + UUID) |
| `source_run_id` | Original bench job name, e.g. `release-20261130-0401`; null if absent |
| `run_id_origin` | `source` or `generated` |
| `attempt` / `lane` | Retry number / `bench` |
| `source_commit` | Full commit of the product under test |
| `test_status` | `passed` / `failed` / `blocked` / `skipped` / `unknown` |
| `reproduction_status` | `verified` / `not_verified` / `blocked`; default `not_verified` means no independent rerun |
| `archive_status` | `complete` / `partial` / `failed` |
| `cases[]` | Per-task UUIDs, matching the top-level dirs in `trials.tar.gz` |
| `image.registry_reference` | Actual `registry@sha256:...`; the authoritative identity (a local tag is only an alias) |
| `product_runtime` | The product is a source-built venv, not an image; adapter sha256s included |
| `target` | target/ref/model/concurrency/window |
| `objects[]` | OBS key, byte size, sha256, and purpose for each archived object |
| `missing[]` | Objects that were not collected and why; **this is the authoritative gap list** |

`objects[].key` is an OBS path. The local relative path is the part after `/lanes/bench/`:

```text
digitalmate/v1/.../attempts/1/lanes/bench/reports/board.json
                                              └──────────────┘
                                              local reports/board.json
```

Notes:

- `objects[].sha256` hashes **file content**; the image digest is a registry identity. Do not mix them.
- `archive_status: complete` means the archive is complete, not that the tests passed.
- `reproduction_status: not_verified` means no independent rerun was done; it does not mean the run
  cannot be reproduced.

### 4.3 `reports/board.json`: the primary analysis file

The dashboard's v2 payload, `schema: digitalmate-bench-gaia-165/v2`.

```json
{
  "raw":     {"pass": 105, "n": 165, "rate": 0.636},
  "product": {"pass": 105, "den": 151, "rate": 0.695},
  "buckets": {"PASS": 105, "ERROR": 14, "FAIL": 46, "NOT_RUN": 0},
  "fail":    {"NonZeroAgentExitCodeError": 14, "wrong-answer": 38, "no-final-answer": 8},
  "latency_ms": {"p50": 124428, "p95": 925194, "n": 165},
  "groups": {"type": [...]},
  "tasks": [...]
}
```

Definitions (the actual rules in `board.py`):

| Metric | Formula | Meaning |
| --- | --- | --- |
| `raw.rate` | `PASS / n` (normally `n = 165`) | All tasks in the denominator; ERROR counts as a miss |
| `product.rate` | `PASS / (n - ERROR - NOT_RUN)` | Denominator is tasks that were actually judged; unfinished ERRORs are removed |
| `buckets.PASS` | `reward == 1.0` | Official GAIA score of 1.0 |
| `buckets.ERROR` | Has `exception_info` | The agent did not finish; this is not a wrong answer |
| `buckets.FAIL` | Neither PASS nor ERROR | Split into `wrong-answer` / `no-final-answer` |
| `fail` | Counts of non-PASS reasons | `wrong-answer` requires `FINAL ANSWER` in the last agent message |

Each row in `tasks[]`:

```json
{
  "id": "GAIA-VAL-0011B22D84-51",
  "level": 1,
  "bucket": "PASS",
  "reason": null,
  "durationMs": 167551,
  "type": "工具/检索",
  "steps": 2,
  "tools": 2,
  "hasFile": false,
  "calls": 29,
  "tokensIn": 834214,
  "tokensOut": 11638
}
```

`id` is a derived label, not the original GAIA UUID:
`GAIA-VAL-<first 10 uppercase hex chars of sha256(uuid)>-<sequence>`.
**You cannot recover the UUID from `id`.** See §5.2.

### 4.4 `reports/summary.json`: dm-cron wrapper state

Written by the nightly script, not by Nullius. Useful fields:

- `target` / `ref` / `date` / `sha`
- `command`: the exact command that ran
- `canary`: results of the 2-task preflight
- `job`: job directory
- `exit` / `seconds`
- `counts`: results / pass / error / types / max_seconds
- `board`: dashboard entry (id, label, raw, product, byType)
- `published` / `status`: whether it was published and the run status

### 4.5 `reports/result.json` and `reports/config.json`

`result.json` is Nullius's job-level file and contains **counts only**:

```json
{
  "id": "release-20261130-0401",
  "started_at": "...",
  "finished_at": "...",
  "n_total_trials": 165,
  "stats": {
    "n_completed_trials": 151,
    "n_errored_trials": 14,
    "n_cancelled_trials": 0,
    "n_running_trials": 0,
    "n_pending_trials": 0
  },
  "served": {"calls": {}, "unnamed": 5072}
}
```

There is no solve rate here. raw/product are computed by `board.json` or `nullius runs`.

`config.json` is the actual job configuration: benchmark, agent, model, provider, backend, image,
concurrency, timeouts, dataset, `standard.plugged`, etc.

### 4.6 `reports/digest.json`: provenance summary

Compresses “what actually ran” into one page:

- `source_commit`, `ref`, `patch_series`
- `image` / `image_tag` / `platform`
- `product_runtime` (kind, runtime_dir, marker, adapter sha256s)
- `model`, `concurrency`, `dataset`
- `counts`
- `window`
- `tokens` (input / output / cache / model_calls / cost)

Use it to answer “was this score produced by the same code and the same image?”

### 4.7 `redaction-report.json` and `issues/`

- `redaction-report.json`: **counts** of redaction hits, never the values. Seeing `[REDACTED]` in
  logs is normal redaction, not a network failure.
- `issues/index.json`: draft index; `exception-*.md`: one draft per exception signature.
  These are **drafts**. `--create-issues` is off by default, so they are not filed issues.
  Wrong answers do not generate an issue; only exception signatures and a ≥10-point product drop do.

### 4.8 `reports/trials.tar.gz`: per-task results and trajectories

Top level is `<uuid>/`. Each directory is **flat**: there is no `agent/` or `verifier/` subdirectory.

```text
<uuid>/
├── result.json       # final result for this task (reward or exception)
├── score.json        # grading detail (only for judged tasks)
├── reward.txt        # plain number; 1.0 = PASS
├── trajectory.json   # ATIF conversation trajectory (human-readable conversation)
├── trace.json        # timeline spans (model/tool call timing)
└── calls.jsonl       # relay record for each model call
```

#### `result.json`

Key fields:

```json
{
  "task_name": "gaia/<uuid>",
  "trial_name": "<uuid>__u0021",
  "source": "gaia",
  "agent_info": {"name": "digitalmate", "version": "", "model_info": {"name": "deepseek-flash"}},
  "environment_setup": {"started_at": "...", "finished_at": "..."},
  "agent_execution":   {"started_at": "...", "finished_at": "..."},
  "verifier":          {"started_at": "...", "finished_at": "..."},
  "agent_result": {
    "n_input_tokens": 5264095,
    "n_output_tokens": 36469,
    "n_cache_tokens": 5138688,
    "cost_usd": null,
    "cost_from": null,
    "n_model_calls": 18
  },
  "standard": {"benchmark": "gaia", "unit": "<uuid>", "image": "...", "environment": "data"},
  "verifier_result": {"rewards": {"reward": 0.0}},
  "exception_info": {"exception_type": "NonZeroAgentExitCodeError", "exception_message": "exit 1"}
}
```

Decision order:

1. `exception_info` present → **ERROR**; do not look at reward.
2. Otherwise `verifier_result.rewards.reward == 1.0` → PASS.
3. Otherwise → FAIL.

`verifier` being `null` means grading never started (typically because the agent errored).

#### `score.json`

Official GAIA grading detail:

```json
{
  "reward": 0.0,
  "passed": false,
  "detail": {
    "model_answer": "42",
    "level": "2",
    "marker": true,
    "dataset_revision": "682dd723...",
    "reason": "official GAIA matching"
  },
  "says": "The authors' scorer, unchanged, ..."
}
```

Notes:

- `detail.model_answer` is the **model's answer**, not the gold answer. The gold answer is not in
  this bundle.
- ERROR tasks have no `score.json` because the verifier never ran. **Missing score ≠ zero.**

#### `trajectory.json`

ATIF format, `schema_version: ATIF-v1.6`:

```json
{
  "session_id": "release-20261130-0401/<uuid>",
  "agent": {"name": "digitalmate", "model_name": "deepseek-flash"},
  "steps": [
    {"step_id": 1, "source": "user",  "message": "You are a general AI assistant ..."},
    {"step_id": 2, "source": "agent", "message": "FINAL ANSWER: Jerome Wiesner"}
  ],
  "final_metrics": {
    "total_prompt_tokens": 5264095,
    "total_completion_tokens": 36469,
    "total_cached_tokens": 5138688,
    "total_steps": 2
  }
}
```

This is the first place to read “how the model answered.” Tool calls and observations are also in
`steps[]`.

#### `trace.json`

A `harbor-trace-v1` timeline: `spans[]` includes `llm_request` and tool spans with
`start_ns` / `end_ns` / `duration_ns` / `tokens` / `content` summaries.

Use it for “which call was slow, which call failed, where the wall time went.”

#### `calls.jsonl`

One JSON object per model call:

```json
{
  "t0": 1795227244.06, "t1": 1795227245.57,
  "path": "/chat/completions",
  "model": "deepseek-flash", "model_asked": "deepseek-flash",
  "status": 200,
  "request": {"n_messages": 1, "last": [...], "stream": false},
  "reply": {"text": "...", "tool_calls": [], "usage": {"input": 226, "output": 64, "cached": 128}},
  "cost_usd": 0.0043, "cost_from": "provider"
}
```

Use it to count 429s, count calls to a model, or reconcile tokens.

### 4.9 `logs/`: job-level and per-task logs

Job-level:

| File | What to look at |
| --- | --- |
| `<target>-nullius.log` | `[nullius] stage=...`; shows whether image/upstream/driver/install/units failed |
| `prepare-<target>.log` | source worktree, patch series, dependency install |
| `driver-<pid>.log` | stderr of each driver/shard; multiple files are normal |
| `events.jsonl` | `job.start`, `trial.queued/started/finished`, with timestamps and trial names |
| `progress.jsonl` | stage progress, useful for locating where it stalled |

Per-task logs live in `logs/trials.tar.gz`, one `<uuid>/` each:

| File | What to look at |
| --- | --- |
| `agent.log` | agent/product process log (DigitalMate internals, including jiuwenswarm runtime) |
| `gateway.log` | one line per model call: time, model, status, error; use it to count 429s |
| `relay.log` | relay process log (listen address, startup failures) |
| `egress.log` | container egress proxy CONNECT allow/deny; hosts may be `[REDACTED]` |

Typical ERROR triage order: `result.json`'s `exception_info` → tail of `agent.log` →
`relay.log` → `gateway.log` → `egress.log`.

### 4.10 `repro/`: reproduction material

| File | Purpose |
| --- | --- |
| `README.md` | Manual steps: commit, image, command, environment, single-task rerun |
| `command.sh` | The original full command |
| `repro.json` | Machine-readable: command, units_file, environment, image, commit, adapter_files, expected |
| `run-identity.json` | target/ref/commit/patch_series/model/concurrency/product_env |
| `run-config.json` | Reserved; usually `{}` |
| `agent.json` | Agent catalogue definition (install, start, capabilities) |
| `run.py` / `gateway.py` / `prepare.py` | Adapter copies; their sha256s are in the manifest |
| `failing-units.txt` | Failed task ids, directly usable with `--units` |
| `inputs.tar.gz` | Task attachments + Bee/WorkSwarm trajectories; **not** an environment image |

The source repository and the venv are **not** in the bundle. The bundle gives the commit, patch
series path, adapter copies, and image digest. `reproduction_status: not_verified` means no
independent rerun was performed at archive time.

### 4.11 `layout.txt`

A one-page directory guide, matching §3. `cat` it first if you like.

---

## 5. From a dashboard number to per-task evidence

### 5.1 Locate the failure class

```bash
cd ~/bench-evidence/20261130-0400

jq '{raw, product, buckets, fail}' reports/board.json

# Non-PASS tasks by bucket
jq -r '.tasks[] | select(.bucket != "PASS")
       | [.id, .bucket, (.reason // "-"), .level, .durationMs, .calls] | @tsv' \
   reports/board.json | sort -k2,2 | head -30

# Exception type counts
jq -r '.tasks[] | select(.bucket == "ERROR") | .reason' \
   reports/board.json | sort | uniq -c
```

### 5.2 Map `GAIA-VAL-...` back to a trial UUID

`board.json`'s `tasks[].id` is `GAIA-VAL-<hash>-<sequence>`, while trial directories use the raw
UUID. The hash is derived from the UUID, so you can match exactly:

```bash
python3 - <<'PY'
import hashlib, json, re, tarfile

board = json.load(open("reports/board.json"))
by_hash = {}
for t in board["tasks"]:
    m = re.match(r"GAIA-VAL-([0-9A-F]+)-\d+$", t["id"])
    if m:
        by_hash[m.group(1)] = t

with tarfile.open("reports/trials.tar.gz") as tf:
    uuids = sorted({m.name.split("/")[0] for m in tf.getmembers() if "/" in m.name})

for u in uuids:
    h = hashlib.sha256(u.encode()).hexdigest()[:10].upper()
    t = by_hash.get(h)
    if t and t["bucket"] != "PASS":
        print(u, t["id"], t["bucket"], t["reason"])
PY
```

> Do not match on the `-01/-02` sequence alone: that only works when all 165 tasks exist and the
> order is identical. The hash match is the stable method.

### 5.3 Pull all evidence for one task

Example: `16d825ff-1623-4176-a5b5-42e0f5c2b0ac` (NonZeroAgentExitCodeError):

```bash
mkdir -p /tmp/one
tar -xzf reports/trials.tar.gz -C /tmp/one 16d825ff-1623-4176-a5b5-42e0f5c2b0ac
ls /tmp/one/16d825ff-1623-4176-a5b5-42e0f5c2b0ac
# result.json  trajectory.json  trace.json  calls.jsonl
# Note: an ERROR task has no score.json / reward.txt
```

Read the conclusion:

```bash
jq '{task: .task_name, reward: .verifier_result.rewards.reward,
     exc: .exception_info, tokens: .agent_result,
     phases: {setup: .environment_setup, agent: .agent_execution, verifier: .verifier}}' \
   /tmp/one/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/result.json
```

Read the conversation:

```bash
jq -r '.steps[] | "\(.step_id)\t\(.source)\t\(.message[0:300])"' \
   /tmp/one/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/trajectory.json
```

> This task is an ERROR, so `steps` may be empty: the agent exited before writing complete ACP
> events. For ERROR tasks, read `trace.json` and `agent.log` first. PASS/FAIL tasks have the full
> conversation in `trajectory.json`.

Read slow calls:

```bash
jq -r '.spans[] | .. | objects | select(.duration_ns)
       | [(.duration_ns/1e6|floor), .kind, .name] | @tsv' \
   /tmp/one/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/trace.json \
 | sort -rn | head -20
```

Read logs:

```bash
mkdir -p /tmp/one-log
tar -xzf logs/trials.tar.gz -C /tmp/one-log 16d825ff-1623-4176-a5b5-42e0f5c2b0ac
tail -100 /tmp/one-log/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/agent.log
grep -c 'status 429' /tmp/one-log/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/gateway.log
```

### 5.4 Judged tasks: answer and score

```bash
tar -xzf reports/trials.tar.gz -C /tmp/one 04a04a9b-226c-43fd-b319-d5e89743676f
jq . /tmp/one/04a04a9b-226c-43fd-b319-d5e89743676f/score.json
cat /tmp/one/04a04a9b-226c-43fd-b319-d5e89743676f/reward.txt
```

`reward.txt` is `1.0` only for PASS; `0.0` is a wrong answer.
`score.json`'s `detail.model_answer` is the model's answer; the gold answer must be looked up in
the GAIA dataset and is not in this bundle.

---

## 6. Browse the bundle with Nullius (optional, verified)

`reports/trials.tar.gz` is flat, while Nullius expects `agent/` and `verifier/` subdirectories.
You can rebuild a **Nullius-readable job** like this:

```bash
JOB=release-20261130-0401
OUT=/tmp/bundled-job/$JOB

rm -rf "$OUT"
mkdir -p "$OUT"
cp reports/config.json reports/result.json "$OUT"/
tar -xzf reports/trials.tar.gz -C "$OUT"

for d in "$OUT"/*/; do
  mkdir -p "$d/agent" "$d/verifier"
  for f in trajectory.json trace.json calls.jsonl; do
    [ -f "$d/$f" ] && mv "$d/$f" "$d/agent/"
  done
  for f in score.json reward.txt; do
    [ -f "$d/$f" ] && mv "$d/$f" "$d/verifier/"
  done
done

/root/nullius/.venv/bin/nullius runs show /tmp/bundled-job "$JOB"
```

Measured output (2026-11-30 release bundle):

```text
release-20261130-0401
  dataset gaia-validation · model deepseek-flash · agent digitalmate · finished
  165 trial(s) of 165 planned: resolved 105 · infra 0 · raw 64% · adjusted 64%
  outcomes: resolved 105 · failed_verification 46 · agent_error 14
```

You can also start the web UI:

```bash
/root/nullius/.venv/bin/nullius serve
# then open /tmp/bundled-job under Runs
```

**Note:** Nullius's `adjusted 64%` and the dashboard's `product 69.5%` are **not the same**.
`NonZeroAgentExitCodeError` is classified by Nullius as `agent_error` (an agent result, not infra),
so those 14 tasks remain in the adjusted denominator. The dashboard's `product` removes all 14.
These are two different conventions; see §7 item 1.

> A job's display name comes from its **directory name**, not `job_name` in `config.json`. The
> directory must be named `release-20261130-0401` for `runs show` to use that id.

---

## 7. Common misreadings

| Symptom | Correct reading |
| --- | --- |
| raw 105/165 vs product 105/151 | raw includes 14 ERRORs; product removes them. product is **not** Nullius adjusted (which excludes only infra; `agent_error` stays in the denominator) |
| `ERROR` / `NonZeroAgentExitCodeError` | The agent process exited non-zero; **not a wrong answer**. No `score.json`; do not treat it as zero |
| A task has no `score.json` | The verifier never ran; there is no verdict. This is not zero |
| `cost_usd: null` or `0.0` | No price configured or no cost recorded; not proof that it was free |
| `board.json`'s `GAIA-VAL-...` | A derived label, not the GAIA UUID; use the hash match in §5.2 |
| No `verifier/score.json` inside the trial tar | The archive flattens it: score is `<uuid>/score.json`, reward is `<uuid>/reward.txt` |
| `[REDACTED]` in `egress.log` | Redaction, not a network failure |
| `archive_status: complete` | Archive is complete, not that tests passed; see `test_status` |
| `test_status: blocked` + a few-KB bundle | Blocked before any task ran; no per-task evidence |
| Trial timestamps are UTC | `summary.md` / `window` use Asia/Shanghai (UTC+8) |
| Large `served.unnamed` / `calls: {}` | The caller did not name a serving provider; not an error |
| `board.json`'s `trials: 1` | One attempt per task, not one task |
| `repro/inputs.tar.gz` is huge | Task attachments + trajectories, not an environment image; cannot run directly |
| `reports/result.json` has no solve rate | It contains counts only; scores are computed in `board.json` or by `nullius runs` |
| Archive status in `summary.md` | After upload, the authoritative state is `manifest.json` |
| `reproduction_status: not_verified` | No independent rerun; not “unreproducible” |
| Rates inside `product.groups` | Each group uses its own `judged` denominator, not the global 151 |

---

## 8. One-page cheat sheet

| Question | Where to look |
| --- | --- |
| What code/image/model ran? | `summary.md`, `manifest.json`, `reports/digest.json` |
| What score did the run get? | `raw` / `product` in `reports/board.json` |
| Which tasks failed, and how? | `buckets` / `fail` / `tasks[]` in `reports/board.json` |
| Which trial does a task map to? | Hash-matching script in §5.2 |
| What was the final answer? | `<uuid>/score.json`'s `detail.model_answer`, `trajectory.json` |
| Why did a task error? | `<uuid>/result.json`'s `exception_info` → `agent.log` |
| Model calls / latency / 429s? | `<uuid>/calls.jsonl`, `gateway.log`, `trace.json` |
| What did it access on the network? | `<uuid>/egress.log` (hosts may be redacted) |
| How do I rerun it? | `repro/README.md`, `repro/command.sh`, `repro/repro.json`, `failing-units.txt` |
| What is missing from the archive? | `manifest.json`'s `missing[]` |
| Are there draft issues? | `reports/issues/index.json` |

---

## 9. What this bundle does not contain

- **Full workspace / `.home` / DigitalMate sqlite**: the archive keeps task inputs, trajectories,
  logs, and results; the agent's runtime database is not included.
- **UI screenshots**: this is a headless bench; there are none, and `reports/issues` explicitly says
  no unrelated images are fabricated.
- **GAIA gold answers**: `score.json` has only the model answer; gold answers live in the GAIA dataset.
- **Source repository, venv, patch mbox**: only the commit, patch-series path, adapter copies, and
  image digest are included.
- **LLM judge records**: GAIA uses the official scorer, not a judge.
- **Access to the private OBS paths**: `manifest.objects[].key` is a logical address; download via
  the public zip or authorized access.

---

## Appendix A: Mapping to the server's raw job directory

| Evidence bundle | Server job (`/root/dm-nightly/jobs/<target>/<job>/`) |
| --- | --- |
| `reports/trials.tar.gz`'s `<uuid>/result.json` | `<uuid>__uNNNN/result.json` |
| `<uuid>/score.json`, `reward.txt` | `<uuid>__uNNNN/verifier/score.json`, `reward.txt` |
| `<uuid>/trajectory.json`, `trace.json`, `calls.jsonl` | same names under `<uuid>__uNNNN/agent/` |
| `logs/trials.tar.gz`'s `<uuid>/agent.log` | `<uuid>__uNNNN/agent/agent.log` |
| `<uuid>/gateway.log` | `<uuid>__uNNNN/agent/gateway.log` |
| `<uuid>/relay.log` | `<uuid>__uNNNN/.work/relay/relay.log` |
| `logs/events.jsonl`, `progress.jsonl` | same names in the job root |
| `reports/result.json`, `config.json` | same names in the job root |
| `logs/<target>-nullius.log`, `driver-*.log` | job root / `.work/` |

The raw job also has `workspace/`, `.home/`, `.work/`, etc.; the archive does not take all of it.
Raw jobs are kept for `DM_KEEP_DAYS` days (default 3). **For long-term evidence, use this zip.**

## Appendix B: A full read-through (2026-11-30 release)

1. `summary.md`: `test status: passed`, raw `105/165`, product `105/151 (69.5%)`,
   agent errors `{"NonZeroAgentExitCodeError": 14}`, commit `36d352db...`.
2. `manifest.json`: `archive_status: complete`, `missing: []`, 165 UUIDs in `cases`,
   image `nullius/base@sha256:5fae...`, `reproduction_status: not_verified`.
3. `reports/board.json`: `buckets {PASS 105, ERROR 14, FAIL 46, NOT_RUN 0}`,
   `fail {NonZeroAgentExitCodeError 14, wrong-answer 38, no-final-answer 8}`.
4. Pick `16d825ff-...` from the 14 ERRORs: `result.json` has
   `exception_info.type = NonZeroAgentExitCodeError`, `verifier = null`, and no `score.json`.
   `agent.log` ends with `DigitalMate Bee task ended: stopped`.
5. Pick `04a04a9b-...` from the 46 FAILs: `score.json` has `reward: 0.0`,
   `detail.model_answer: "42"`, `reason: official GAIA matching`; this is `wrong-answer`.
6. All 105 PASSes have `reward.txt` = `1.0` (and `verifier_result.rewards.reward` = `1.0`).
7. After the §6 rebuild, Nullius reports `resolved 105 · failed_verification 46 · agent_error 14`,
   with raw/adjusted both 64%. The gap to the dashboard's product 69.5% is whether ERRORs enter
   the denominator.

---

## Appendix C: Where each field comes from

| Field | Producer | File |
| --- | --- | --- |
| `raw` / `product` / `buckets` / `tasks[]` | `dm-cron/board.py` | `reports/board.json` |
| `command` / `canary` / `counts` / `published` | `dm-cron/nightly.py` | `reports/summary.json` |
| `n_total_trials` / `stats` | Nullius `standard/job.py` | `reports/result.json` |
| `reward` / `passed` / `detail` | Official GAIA scorer (via the Nullius driver) | `<uuid>/score.json`, `reward.txt` |
| `steps[]` | Nullius ACP events → ATIF | `<uuid>/trajectory.json` |
| `spans[]` | Nullius relay/ACP timing | `<uuid>/trace.json` |
| Each model call | Nullius relay | `<uuid>/calls.jsonl` |
| `objects[]` / `missing[]` | `dm-cron/archive.py` | `manifest.json` |
| Redaction counts | `dm-cron/archive.py` | `reports/redaction-report.json` |
