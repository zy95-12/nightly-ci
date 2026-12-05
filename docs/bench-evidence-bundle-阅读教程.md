# Bench 证据包阅读教程

> 适用对象：`dm-cron` 定时任务（main / release）跑完 GAIA 165 后，在看板 bench 页点
> **「下载本轮数据 ↓」** 得到的 `bench-evidence-<YYYYMMDD-HHMM>.zip`。
>
> 实测样本：`bench-evidence-20261130-0400.zip`（release，2026-11-30，raw 105/165）。
> 文中所有字段和命令都在这个包上实际跑过。

这套包回答的是：**这一轮跑了什么、得了多少分、每一分/每一个错误对应哪条证据、怎么复现**。
它不是 Nullius 的实时数据库，也不是完整容器快照，而是 `archive.py` 从 job 目录里挑出来、
脱敏后打包的证据快照。

---

## 0. 先记住三件事

1. **zip 根目录就是 evidence 根目录**，没有 `evidence/` 这一层。解压后直接看到
   `summary.md`、`manifest.json`、`logs/`、`reports/`、`repro/`。
2. **先读 `summary.md`，再读 `reports/board.json`，最后才进两个 `trials.tar.gz` 找单题。**
   不要一上来就解压逐题日志。
3. **看板的 `product` 不是 Nullius 的 `adjusted solve rate`。** 两者分母规则不同，详见 §6。

---

## 1. 下载、校验、解压

### 1.1 文件从哪来

流水线顺序：

```text
nullius standard run gaia digitalmate ...
  → /root/dm-nightly/jobs/<target>/<job>/        原始 job（服务器上只留 3 天）
  → archive.py                                 收集、脱敏、写 manifest → evidence/
  → bundle.py                                  把 evidence/ 原样打成 zip
  → GitHub Release 附件                          agent-ci-infra/dashboard, tag bench-evidence-*
  → 看板 bench 页「下载本轮数据 ↓」
```

zip 名形如 `bench-evidence-20261130-0400.zip`，约 **0.5–0.6 GB**，因为默认是**全量包**，
里面含 `repro/inputs.tar.gz`（任务附件 + Bee/WorkSwarm 轨迹）。手动用 `bundle.py --slim`
打出来的包会小很多，但没有这个文件。

如果 zip 只有 **几 KB 到十几 KB**，说明这一轮在跑题前就被 blocked 了（例如 2026-11-30 的
main 包只有 6 KB），不是下载坏了。先看 `summary.md` 的 `test status: blocked`。

### 1.2 校验

看板 `runs.json` 里这一轮的 `evidence` 块带：

```json
{
  "format": "zip",
  "bundle_url": "https://github.com/.../bench-evidence-20261130-0400.zip",
  "bundle_bytes": 619445644,
  "bundle_sha256": "……",
  "archive_run_id": "20261129T200001Z-..."
}
```

下载后先比对：

```bash
sha256sum bench-evidence-20261130-0400.zip
# 与看板条目里的 bundle_sha256 一致再解压
```

`manifest.json` 里的 `objects[].sha256` 校验的是**包内每个文件**，不是整个 zip；
整个 zip 的 hash 只在看板条目 / Release 说明里。

### 1.3 解压

```bash
mkdir -p ~/bench-evidence/20261130-0400
unzip -q bench-evidence-20261130-0400.zip -d ~/bench-evidence/20261130-0400
cd ~/bench-evidence/20261130-0400
ls
# layout.txt  manifest.json  summary.md  logs/  reports/  repro/
```

---

## 2. 30 秒判断这一轮能不能用

按顺序看四个值：

| 看哪 | 字段 | 怎么读 |
| --- | --- | --- |
| `summary.md` | `test status` | `passed` / `failed` / `blocked` / `skipped` / `unknown` |
| `manifest.json` | `archive_status` | `complete` / `partial` / `failed`；缺什么看 `missing[]` |
| `manifest.json` | `cases` | 这一轮实际有多少题的证据；正常 GAIA 是 165 个 UUID |
| `reports/board.json` | `raw` / `product` / `buckets` | 分数与 PASS / ERROR / FAIL / NOT_RUN 分布 |

**`test_status` 和 `archive_status` 是两件事**：前者是测试结论，后者是归档完整性。
归档 `partial` 不代表测试失败；测试 `passed` 也不代表每个对象都上传成功。

一条命令：

```bash
jq '{raw, product, buckets, fail, latency_ms}' reports/board.json
```

---

## 3. 目录地图

```text
bench-evidence-20261130-0400/
├── layout.txt                         # 一页目录说明
├── summary.md                         # 人读的一页结论（先看这个）
├── manifest.json                      # 归档清单：身份、对象、sha256、缺失项
├── logs/
│   ├── release-nullius.log            # nullius 主流程 stdout（stage=...）
│   ├── prepare-release.log            # 取源码、打补丁、prepare
│   ├── driver-<pid>.log               # 各 driver/分片进程日志（可能多个）
│   ├── events.jsonl                   # job/trial 事件流（实时看板的数据源）
│   ├── progress.jsonl                 # stage 进度（plan/image/upstream/driver/install/units）
│   └── trials.tar.gz                  # 逐题运行日志：<uuid>/{agent,gateway,egress,relay}.log
├── reports/
│   ├── result.json                    # Nullius 的 job 级计数（只有总数，没有 solve rate）
│   ├── config.json                    # 这一轮实际跑的 job 配置
│   ├── summary.json                   # dm-cron 包装层状态：canary、命令、counts、发布状态
│   ├── board.json                     # 看板 v2 数据：raw/product/buckets/tasks[]（分析主力）
│   ├── digest.json                    # 溯源摘要：commit、补丁串、镜像 digest、模型、tokens
│   ├── redaction-report.json          # 脱敏命中统计（不记录原值）
│   ├── trials.tar.gz                  # 逐题结果：<uuid>/{result,score,reward,trajectory,trace,calls}
│   └── issues/
│       ├── index.json                 # 草稿 issue 索引
│       └── exception-*.md             # 按异常签名生成的草稿（不是已提交的 issue）
└── repro/
    ├── README.md                      # 人工复现说明
    ├── command.sh                     # 原始命令行
    ├── repro.json                     # 机器可读的复现信息
    ├── run-identity.json              # commit / ref / 补丁串 / 模型 / 产品环境变量
    ├── run-config.json                # 预留字段，常见为 {}
    ├── agent.json                     # agent catalogue 定义
    ├── run.py / gateway.py / prepare.py   # 适配器副本
    ├── failing-units.txt              # 本轮失败题，可直接给 --units
    └── inputs.tar.gz                  # 任务附件 + Bee/WorkSwarm 轨迹（约 0.5 GB）
```

> 两个 `trials.tar.gz` 都以 **GAIA 的 task UUID** 为顶层目录名，不是看板上的
> `GAIA-VAL-...` id。对应方法见 §5.2。

---

## 4. 文件逐个讲

### 4.1 `summary.md`：先读这一页

人读摘要，包含：

- archive run id、source run id、source commit、ref、补丁串路径
- 模型 / 并发 / 单题超时
- 时间窗（Asia/Shanghai）
- `test status`、raw、product
- agent 异常类型与次数
- tokens / cost
- cases 数、task inputs 数
- 实际镜像 digest、runtime 状态
- 产品环境变量
- 草稿 issue 数、复现状态
- 归档状态提示

它是在归档打包时生成的，**上传后的最终状态以 `manifest.json` 为准**。

### 4.2 `manifest.json`：证据包的身份证

关键字段：

| 字段 | 含义 |
| --- | --- |
| `schema` | `digitalmate.evidence-manifest/v1` |
| `run_id` | 归档系统生成的运行 ID（UTC 时间 + UUID） |
| `source_run_id` | 原始 bench job 名，如 `release-20261130-0401`；没有就是 null |
| `run_id_origin` | `source` 或 `generated` |
| `attempt` / `lane` | 重试编号 / `bench` |
| `source_commit` | 被测产品源码的完整 commit |
| `test_status` | `passed` / `failed` / `blocked` / `skipped` / `unknown` |
| `reproduction_status` | `verified` / `not_verified` / `blocked`；默认是 `not_verified`，表示没有独立重跑过 |
| `archive_status` | `complete` / `partial` / `failed` |
| `cases[]` | 逐题 UUID 列表，和 `trials.tar.gz` 顶层目录一一对应 |
| `image.registry_reference` | 实际镜像的 `registry@sha256:...`，这是权威身份；本地 tag 只是别名 |
| `product_runtime` | 产品不是镜像，而是按 commit 构建的 venv；附适配器文件 sha256 |
| `target` | target/ref/model/concurrency/window |
| `objects[]` | 每个归档对象的 OBS key、字节数、sha256、purpose |
| `missing[]` | 没收集到的对象及原因；**缺什么以这里为准** |

`objects[].key` 是 OBS 路径。本地相对路径 = key 中 `/lanes/bench/` 之后的部分：

```text
digitalmate/v1/.../attempts/1/lanes/bench/reports/board.json
                                              └──────────────┘
                                              本地 reports/board.json
```

注意：

- `objects[].sha256` 是**文件内容**的 hash；镜像 digest 是 registry 身份，两者不能混。
- `archive_status: complete` 只表示归档齐了，不表示测试通过。
- `reproduction_status: not_verified` 只表示没在独立环境重跑，不代表不能复现。

### 4.3 `reports/board.json`：分析主力

看板用的 v2 数据，`schema: digitalmate-bench-gaia-165/v2`。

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

定义（`board.py` 的实际规则）：

| 指标 | 公式 | 说明 |
| --- | --- | --- |
| `raw.rate` | `PASS / n`（正常一轮 `n = 165`） | 分母是全部题，ERROR 也算没通过 |
| `product.rate` | `PASS / (n - ERROR - NOT_RUN)` | 分母是“真正判过的题”，把没跑完的 ERROR 拿掉 |
| `buckets.PASS` | `reward == 1.0` | GAIA 官方判分 1.0 |
| `buckets.ERROR` | 有 `exception_info` | agent 没正常结束，不是答错 |
| `buckets.FAIL` | 既不是 PASS 也不是 ERROR | 再分 `wrong-answer` / `no-final-answer` |
| `fail` | 非 PASS 的原因计数 | `wrong-answer` 要求最后一条 agent 消息含 `FINAL ANSWER` |

`tasks[]` 每行：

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

`id` 不是 GAIA 原始 UUID，而是派生标签：
`GAIA-VAL-<sha256(uuid) 前 10 位大写>-<序号>`。**不能从 `id` 反推 UUID**，对应方法见 §5.2。

### 4.4 `reports/summary.json`：dm-cron 包装层状态

这是 nightly 脚本写的，不是 Nullius 的 job 结果。常用字段：

- `target` / `ref` / `date` / `sha`
- `command`：实际执行的完整命令
- `canary`：开跑前 2 题冒烟的结果
- `job`：job 目录
- `exit` / `seconds`
- `counts`：results / pass / error / types / max_seconds
- `board`：看板条目（id、label、raw、product、byType）
- `published` / `status`：是否发布、本轮状态

### 4.5 `reports/result.json` 与 `reports/config.json`

`result.json` 是 Nullius 的 job 级文件，**只有计数**：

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

它没有 solve rate。raw/product 是 `board.json` 或 `nullius runs` 现算的。

`config.json` 是实际 job 配置：benchmark、agent、model、provider、backend、image、并发数、
超时、数据集、`standard.plugged` 等。

### 4.6 `reports/digest.json`：溯源摘要

把“这轮到底跑了什么”压成一页：

- `source_commit`、`ref`、`patch_series`
- `image` / `image_tag` / `platform`
- `product_runtime`（kind、runtime_dir、marker、适配器 sha256）
- `model`、`concurrency`、`dataset`
- `counts`
- `window`
- `tokens`（input / output / cache / model_calls / cost）

要回答“这个分数是不是同一个代码、同一个镜像跑出来的”，看这里。

### 4.7 `redaction-report.json` 与 `issues/`

- `redaction-report.json`：脱敏命中的**计数**，不记录原值。日志里看到 `[REDACTED]`
  是正常脱敏，不是网络失败。
- `issues/index.json`：草稿索引；`exception-*.md`：按异常签名生成的一题一稿。
  这些是**草稿**，`--create-issues` 默认关闭，不等于已经提单。
  答错题不会生成 issue；只有异常签名和 product 环比大跌才生成。

### 4.8 `reports/trials.tar.gz`：逐题结果与轨迹

顶层是 `<uuid>/`，每个目录里是**扁平**的，没有 `agent/`、`verifier/` 子目录：

```text
<uuid>/
├── result.json       # 这一题的最终结果（reward 或 exception）
├── score.json        # 判分明细（只有判过的题才有）
├── reward.txt        # 纯数字，1.0 = PASS
├── trajectory.json   # ATIF 对话轨迹（人读 conversation）
├── trace.json        # 时间线 spans（模型调用/工具调用的耗时）
└── calls.jsonl       # 每次模型调用的 relay 记录
```

#### `result.json`

关键字段：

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

判定顺序：

1. 有 `exception_info` → 这一题是 **ERROR**，不要看 reward；
2. 否则 `verifier_result.rewards.reward == 1.0` → PASS；
3. 否则 → FAIL。

`verifier` 为 `null` 表示判分步骤根本没开始（典型是 agent 异常）。

#### `score.json`

GAIA 官方判分明细：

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

注意：

- `detail.model_answer` 是**模型答案**，不是标准答案；gold answer 不在这个包里。
- ERROR 题没有 `score.json`，因为 verifier 没跑。**没有分数 ≠ 0 分**。

#### `trajectory.json`

ATIF 格式，`schema_version: ATIF-v1.6`：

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

这是读“模型到底怎么答的”的首选文件。工具调用及观察也在 `steps[]` 里。

#### `trace.json`

`harbor-trace-v1` 时间线：`spans[]` 里有 `llm_request` 和工具 span，带
`start_ns` / `end_ns` / `duration_ns` / `tokens` / `content` 摘要。

适合回答“哪次调用慢、哪次调用失败、总耗时花在哪”。

#### `calls.jsonl`

一行一次模型调用：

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

数 429、数某个模型的调用次数、核对 token，都用它。

### 4.9 `logs/`：job 级和逐题日志

job 级：

| 文件 | 看什么 |
| --- | --- |
| `<target>-nullius.log` | `[nullius] stage=...`，判断是 image/upstream/driver/install/units 哪一步失败 |
| `prepare-<target>.log` | 源码 worktree、补丁串、依赖安装 |
| `driver-<pid>.log` | 每个 driver/分片的 stderr，多个文件是正常现象 |
| `events.jsonl` | `job.start`、`trial.queued/started/finished`，有时间线和 trial 名 |
| `progress.jsonl` | 阶段进度，便于对齐卡在哪一步 |

逐题日志在 `logs/trials.tar.gz`，每个 `<uuid>/` 下：

| 文件 | 看什么 |
| --- | --- |
| `agent.log` | agent/产品进程日志（DigitalMate 内部，含 jiuwenswarm 运行时） |
| `gateway.log` | 每次模型调用一行：时间、模型、status、error；数 429 用这个 |
| `relay.log` | relay 进程日志（监听地址、启动失败等） |
| `egress.log` | 容器出口代理的 CONNECT allow/deny；host 可能已 `[REDACTED]` |

典型 ERROR 排查顺序：`result.json` 的 `exception_info` → `agent.log` 末尾 →
`relay.log` → `gateway.log` → `egress.log`。

### 4.10 `repro/`：复现材料

| 文件 | 用途 |
| --- | --- |
| `README.md` | 人工步骤：commit、镜像、命令、环境变量、单题重跑 |
| `command.sh` | 原始完整命令 |
| `repro.json` | 机器可读：command、units_file、environment、image、commit、adapter_files、expected |
| `run-identity.json` | target/ref/commit/patch_series/model/concurrency/product_env |
| `run-config.json` | 预留，常见 `{}` |
| `agent.json` | agent catalogue 定义（安装、启动、能力） |
| `run.py` / `gateway.py` / `prepare.py` | 适配器副本，和 manifest 里的 sha256 对应 |
| `failing-units.txt` | 本轮失败题 id，可直接 `--units` 重跑 |
| `inputs.tar.gz` | 任务附件 + Bee/WorkSwarm 轨迹；**不是环境镜像** |

复现需要的源码仓库和 venv **不在包里**：包只给了 commit、补丁串路径、适配器副本和镜像 digest。
`reproduction_status: not_verified` 表示归档时没有独立重跑过。

### 4.11 `layout.txt`

一页目录说明，内容与 §3 一致，适合先 `cat` 一眼。

---

## 5. 从看板数字追到单题证据

### 5.1 先定位到哪一类失败

```bash
cd ~/bench-evidence/20261130-0400

jq '{raw, product, buckets, fail}' reports/board.json

# 非 PASS 的题，按 bucket 看
jq -r '.tasks[] | select(.bucket != "PASS")
       | [.id, .bucket, (.reason // "-"), .level, .durationMs, .calls] | @tsv' \
   reports/board.json | sort -k2,2 | head -30

# 异常类型计数
jq -r '.tasks[] | select(.bucket == "ERROR") | .reason' \
   reports/board.json | sort | uniq -c
```

### 5.2 把 `GAIA-VAL-...` 映射回 trial UUID

`board.json` 的 `tasks[].id` 是 `GAIA-VAL-<hash>-<序号>`，trial 目录是原始 UUID。
hash 由 UUID 算出来，所以可以精确匹配：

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

> 不要用 `-01/-02` 序号硬对：那只在 165 题全都存在且顺序一致时才成立。
> 用 hash 匹配最稳。

### 5.3 取一题的全部证据

以 `16d825ff-1623-4176-a5b5-42e0f5c2b0ac`（NonZeroAgentExitCodeError）为例：

```bash
mkdir -p /tmp/one
tar -xzf reports/trials.tar.gz -C /tmp/one 16d825ff-1623-4176-a5b5-42e0f5c2b0ac
ls /tmp/one/16d825ff-1623-4176-a5b5-42e0f5c2b0ac
# result.json  trajectory.json  trace.json  calls.jsonl
# 注意：ERROR 题没有 score.json / reward.txt
```

看结论：

```bash
jq '{task: .task_name, reward: .verifier_result.rewards.reward,
     exc: .exception_info, tokens: .agent_result,
     phases: {setup: .environment_setup, agent: .agent_execution, verifier: .verifier}}' \
   /tmp/one/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/result.json
```

看对话：

```bash
jq -r '.steps[] | "\(.step_id)\t\(.source)\t\(.message[0:300])"' \
   /tmp/one/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/trajectory.json
```

> 这题是 ERROR，`steps` 可能为空：agent 在写出完整 ACP 事件前就退出了。
> 异常题优先看 `trace.json` 和 `agent.log`；PASS/FAIL 题的 `trajectory.json` 才是完整对话。

看慢调用：

```bash
jq -r '.spans[] | .. | objects | select(.duration_ns)
       | [(.duration_ns/1e6|floor), .kind, .name] | @tsv' \
   /tmp/one/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/trace.json \
 | sort -rn | head -20
```

看日志：

```bash
mkdir -p /tmp/one-log
tar -xzf logs/trials.tar.gz -C /tmp/one-log 16d825ff-1623-4176-a5b5-42e0f5c2b0ac
tail -100 /tmp/one-log/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/agent.log
grep -c 'status 429' /tmp/one-log/16d825ff-1623-4176-a5b5-42e0f5c2b0ac/gateway.log
```

### 5.4 判过的题：看答案与判分

```bash
tar -xzf reports/trials.tar.gz -C /tmp/one 04a04a9b-226c-43fd-b319-d5e89743676f
jq . /tmp/one/04a04a9b-226c-43fd-b319-d5e89743676f/score.json
cat /tmp/one/04a04a9b-226c-43fd-b319-d5e89743676f/reward.txt
```

`reward.txt` 是 `1.0` 才是 PASS；`0.0` 是答错。
`score.json` 的 `detail.model_answer` 是模型答案；标准答案需另查 GAIA 数据集，包里没有。

---

## 6. 用 Nullius 直接浏览证据包（可选，已实测）

`reports/trials.tar.gz` 是扁平结构，Nullius 读的是 `agent/` 和 `verifier/` 子目录。
可以按下面步骤还原成一个 **Nullius 能读的 job**：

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

实测输出（2026-11-30 release 包）：

```text
release-20261130-0401
  dataset gaia-validation · model deepseek-flash · agent digitalmate · finished
  165 trial(s) of 165 planned: resolved 105 · infra 0 · raw 64% · adjusted 64%
  outcomes: resolved 105 · failed_verification 46 · agent_error 14
```

也可以起页面：

```bash
/root/nullius/.venv/bin/nullius serve
# 然后在 Runs 里打开 /tmp/bundled-job
```

**注意**：Nullius 的 `adjusted 64%` 和看板的 `product 69.5%` **不一样**。
`NonZeroAgentExitCodeError` 在 Nullius 分类里是 `agent_error`（算 agent 的结果，不进 infra），
所以 14 题仍在 adjusted 分母里；看板 `product` 则把这 14 题整体拿掉。
这是两套口径，见 §7 第 1 条。

> job 的显示名取**目录名**，不是 `config.json` 里的 `job_name`。目录必须叫
> `release-20261130-0401`，`runs show` 的 id 才是它。

---

## 7. 常见误读（重点）

| 现象 | 正确读法 |
| --- | --- |
| raw 105/165 vs product 105/151 | raw 含 14 个 ERROR；product 把 ERROR 拿掉。product **不是** Nullius 的 adjusted（后者只排除 infra，agent_error 仍在分母） |
| `ERROR` / `NonZeroAgentExitCodeError` | agent 进程非零退出，**不是答错**；没有 `score.json`，不要当 0 分 |
| 某题没有 `score.json` | verifier 没跑，没有裁决；不是 0 分 |
| `cost_usd: null` 或 `0.0` | 没配价格或没记录到，不代表真的免费 |
| `board.json` 的 `GAIA-VAL-...` | 派生标签，不是 GAIA UUID；用 §5.2 的 hash 匹配 |
| 逐题 tar 里找不到 `verifier/score.json` | 归档时拍平了：分数在 `<uuid>/score.json`，reward 在 `<uuid>/reward.txt` |
| `egress.log` 里 `[REDACTED]` | 脱敏，不是网络失败 |
| `archive_status: complete` | 归档完整，不代表测试通过；测试结论看 `test_status` |
| `test_status: blocked` + 几 KB 的包 | 跑题前就被挡了，没有逐题证据 |
| trial 时间戳是 UTC | `summary.md` / `window` 是 Asia/Shanghai（UTC+8） |
| `served.unnamed` 很大 / `calls: {}` | 调用方没报 serving provider，不是错误 |
| `board.json` 的 `trials: 1` | 每题 1 次尝试，不是只有 1 题 |
| `repro/inputs.tar.gz` 很大 | 任务附件 + 轨迹，不是环境镜像，不能直接拿来跑 |
| `reports/result.json` 没有 solve rate | 它只有计数；分数在 `board.json` 或 `nullius runs` 现算 |
| `summary.md` 的 archive 状态 | 上传后的最终状态以 `manifest.json` 为准 |
| `reproduction_status: not_verified` | 只是没独立重跑过，不是“不可复现” |
| `product` 分组里的率 | 每个 group 用自己的 `judged` 做分母，不是全局 151 |

---

## 8. 一页速查表

| 你想回答 | 看这个 |
| --- | --- |
| 这轮跑的是什么代码/镜像/模型？ | `summary.md`、`manifest.json`、`reports/digest.json` |
| 这轮多少分？ | `reports/board.json` 的 `raw` / `product` |
| 哪些题错、错在哪类？ | `reports/board.json` 的 `buckets` / `fail` / `tasks[]` |
| 某题对应哪个 trial？ | §5.2 的 hash 映射脚本 |
| 某题的最终答案？ | `<uuid>/score.json` 的 `detail.model_answer`、`trajectory.json` |
| 某题为什么异常？ | `<uuid>/result.json` 的 `exception_info` → `agent.log` |
| 模型调用/耗时/429？ | `<uuid>/calls.jsonl`、`gateway.log`、`trace.json` |
| 网络访问了什么？ | `<uuid>/egress.log`（host 可能脱敏） |
| 怎么重跑？ | `repro/README.md`、`repro/command.sh`、`repro/repro.json`、`failing-units.txt` |
| 归档缺了什么？ | `manifest.json` 的 `missing[]` |
| 有没有草稿 issue？ | `reports/issues/index.json` |

---

## 9. 这个包里没有什么

- **完整 workspace / `.home` / DigitalMate sqlite**：归档只保留 task 输入、轨迹、日志和结果；
  agent 的运行时数据库不在包里。
- **UI 截图**：headless bench，没有截图；`reports/issues` 里也明确写了不伪造。
- **GAIA 标准答案**：`score.json` 只有模型答案；gold answer 在 GAIA 数据集里。
- **源码仓库、venv、补丁 mbox 本体**：只有 commit、补丁串路径、适配器副本、镜像 digest。
- **LLM judge 记录**：GAIA 用官方 scorer，不走 judge。
- **OBS 私有地址的访问权**：`manifest.objects[].key` 是逻辑地址，下载走公开 zip 或授权访问。

---

## 附录 A：与服务器原始 job 目录的对应

| 证据包 | 服务器原始 job（`/root/dm-nightly/jobs/<target>/<job>/`） |
| --- | --- |
| `reports/trials.tar.gz` 的 `<uuid>/result.json` | `<uuid>__uNNNN/result.json` |
| `<uuid>/score.json`、`reward.txt` | `<uuid>__uNNNN/verifier/score.json`、`reward.txt` |
| `<uuid>/trajectory.json`、`trace.json`、`calls.jsonl` | `<uuid>__uNNNN/agent/` 下同名文件 |
| `logs/trials.tar.gz` 的 `<uuid>/agent.log` | `<uuid>__uNNNN/agent/agent.log` |
| `<uuid>/gateway.log` | `<uuid>__uNNNN/agent/gateway.log` |
| `<uuid>/relay.log` | `<uuid>__uNNNN/.work/relay/relay.log` |
| `logs/events.jsonl`、`progress.jsonl` | job 根目录同名文件 |
| `reports/result.json`、`config.json` | job 根目录同名文件 |
| `logs/<target>-nullius.log`、`driver-*.log` | job 根目录 / `.work/` |

原始 job 还多出 `workspace/`、`.home/`、`.work/` 等，归档时没有全部带走。
原始 job 只保留 `DM_KEEP_DAYS` 天（默认 3 天），**长期证据以这个 zip 为准**。

## 附录 B：一轮完整阅读示例（2026-11-30 release）

1. `summary.md`：`test status: passed`，raw `105/165`，product `105/151 (69.5%)`，
   agent errors `{"NonZeroAgentExitCodeError": 14}`，commit `36d352db...`。
2. `manifest.json`：`archive_status: complete`，`missing: []`，`cases` 165 个 UUID，
   镜像 `nullius/base@sha256:5fae...`，`reproduction_status: not_verified`。
3. `reports/board.json`：`buckets {PASS 105, ERROR 14, FAIL 46, NOT_RUN 0}`，
   `fail {NonZeroAgentExitCodeError 14, wrong-answer 38, no-final-answer 8}`。
4. 14 个 ERROR 中取 `16d825ff-...`：`result.json` 有
   `exception_info.type = NonZeroAgentExitCodeError`，`verifier = null`，没有 `score.json`；
   `agent.log` 末尾是 `DigitalMate Bee task ended: stopped`。
5. 46 个 FAIL 中取 `04a04a9b-...`：`score.json` 的 `reward: 0.0`、
   `detail.model_answer: "42"`、`reason: official GAIA matching`，属于 `wrong-answer`。
6. 105 个 PASS 的判据都是 `reward.txt` = `1.0`（`result.json` 的
   `verifier_result.rewards.reward` 同为 `1.0`）。
7. 用 §6 还原后，Nullius 显示 `resolved 105 · failed_verification 46 · agent_error 14`，
   raw/adjusted 都是 64%；这与看板 product 69.5% 的差异来自 ERROR 是否进分母。

---

## 附录 C：字段来源速查

| 字段 | 产生者 | 文件 |
| --- | --- | --- |
| `raw` / `product` / `buckets` / `tasks[]` | `dm-cron/board.py` | `reports/board.json` |
| `command` / `canary` / `counts` / `published` | `dm-cron/nightly.py` | `reports/summary.json` |
| `n_total_trials` / `stats` | Nullius `standard/job.py` | `reports/result.json` |
| `reward` / `passed` / `detail` | GAIA 官方 scorer（经 Nullius driver） | `<uuid>/score.json`、`reward.txt` |
| `steps[]` | Nullius ACP 事件 → ATIF | `<uuid>/trajectory.json` |
| `spans[]` | Nullius relay/ACP 计时 | `<uuid>/trace.json` |
| 每次模型调用 | Nullius relay | `<uuid>/calls.jsonl` |
| `objects[]` / `missing[]` | `dm-cron/archive.py` | `manifest.json` |
| redaction 统计 | `dm-cron/archive.py` | `reports/redaction-report.json` |
