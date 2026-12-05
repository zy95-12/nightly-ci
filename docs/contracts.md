# release 流水线依赖的接口契约

夜间 GAIA 流水线（`run.sh release` → `nightly.py`）跨三层：DigitalMate release 分支、我们自己的
补丁串 + 适配器 override、Nullius catalogue/CLI。任何一层改了下面这些点，跑批就会坏。
`contracts.py` 在每次 `prepare_catalogue` 之后、`prepare_runtime` 之前逐条检查（当前 54 项），
失败会直接报 `interface contract broken: <条目>`，不再等 canary 给一个模糊错误。

约定：**行为语义**（例如“回执里的 answer 什么时候是 null”）没法用字符串检查，由 canary 兜底；
这里是**结构性契约**。

## 1. 产品仓库自带的 `.nullius/agents/digitalmate/`

`prepare_catalogue()` 每次从 worktree 拷 `run.py`/`gateway.py`/`prepare.py` 进 catalogue，
所以这三份文件归产品仓库所有；我们只 override `gateway.py`（见第 2 节）。

### run.py

| 契约 | 我们怎么用 | 断了的表现 |
|---|---|---|
| `server_engine.engine_cli serve` + `--workspace/--host/--port` | 启动产品服务 | 启动即失败 |
| `--hive-results --hive-turns --hive-bees --hive-bee-effects` | 打开 Hive RPC | `hive.result.get` 不可用 |
| `/health/ready`、端口 `18092` | 就绪探测 + WS 地址 | 5 分钟就绪超时 |
| `dm_hive_tools.workspace --state-dir/--project-dir` | 每 trial 建隔离工作区 | 工作区未绑定 |
| `.digitalmate-runtime-ready`（内容 `hive-v1\n<sha>`） | 运行时缓存与一致性 | 每次重建/误用旧运行时 |
| `DIGITALMATE_WORKSWARM_COMMAND` + `workswarm_launcher.py` | Bee/WorkSwarm 子进程 | 回合跑不起来 |
| `for key in ("NO_PROXY", "no_proxy"):` | `prepare_catalogue()` 在此处插入环境转发 | 直接报错（已有大锁） |
| `DIGITALMATE_*` 白名单转发（PAGE_READ_PROXY / KEENABLE / TRAJECTORY） | 页面读取、搜索、轨迹 | 环境回归（11-24 事故） |

### prepare.py

| 契约 | 说明 |
|---|---|
| `harness/personal-agent/deploy/install_runtime.py --harness-dir --wheel-dir` | 运行时构建入口 |
| 恰好一个 `openjiuwen-*.whl` | 多/为零都视为失败 |
| 安装 `source`、`plugins`、`temp/history-context-recovery`、`agent_bridge[geo,agent]` | 依赖集合 |

### 产品运行路径

`state/<lane>/.jiuwenswarm/.trace`（`workswarm`、`bee-workswarm`）是轨迹导出的来源；
`run.py` 在 trial 结束前把它拷到 `workspace/.bench-trajectories/`。

## 2. Gateway 协议（我们的 override ↔ 产品 server）

`adapter/release/gateway.py` 是我们维护的 override，它说这些话：

| 方向 | 契约 |
|---|---|
| 请求 | `digitalmate.request` + `action=room.home` → `room_id` |
| 请求 | `digitalmate.request` + `action=room.message` + `submission_id` + `text` → `hive_reply` |
| 回执 | `hive_reply{status, message_id, answer, task_refs}`；`status ∈ {committed, COMPLETED, accepted, pending, failed}` |
| 事件 | `hive.beebou.reply{outcome, trigger, source_seq, source_message_id, text, task_refs, event_id, final}` |
| 事件 | `digitalmate.task.text{task_id, state, text}` |
| 轮询 | `hive.result.get{task_ref}` → `status ∈ {pending, available, waiting_user}`；`TARGET_STALE / ANSWER_CLOSED / CONFLICT` 视为竞态继续等 |
| 停止 | `hive.bee.stop{operation_id, task_ref}` |

**语义变更（2026-12-01 起）**：派发了 Bee 的回合以 `status=committed, answer=null` 立即返回，
答案随后由 `hive.beebou.reply.text` / `digitalmate.task.text` 送达。override 必须等迟到答案，
不能把 `answer=null` 判成“没交答案”。

## 3. 观测字段（证据、看板、时延统计依赖）

| 事件 | 用到的字段 |
|---|---|
| `digitalmate_hive_message_received` | `message_id`, `at_ms`（时延起点） |
| `digitalmate_hive_reply_visible` | `phase`(quick/normal/failed), `text_chars`, `via` |
| `digitalmate_hive_model_call` | `latency_ms`, `messages`, `cache_read_tokens`, `input_kind`, `logical_call_id` |
| `digitalmate_hive_quick_outcome` | `status`, `code`, `mode`（本次故障的定位点） |
| `digitalmate_hive_bee_runtime` / `_bee_lane` | `bee_id`, `task_ref`, `runtime_session` |
| `digitalmate_beebou_live_state` / `_context_projection` | 上下文与工具裁剪统计 |

这些字段缺了不会立刻挂，但看板/报告会缺列——改字段要同步 `board.py`、`trajectories.py` 和日报口径。

## 4. 我们的补丁串（`patches/release.mbox`，5 个提交）

触点文件：`hive_home_trial.py`、`.nullius/agents/digitalmate/*`、Hive project workspace 绑定、
`ModelGatewayProxy.post_json` 的存在性。产品改到这些文件就可能 `git am` 冲突 →
整轮 `BLOCKED`（main 目前就是第 1 个补丁在 `hive_home_trial.py` 上冲突）。冲突是显式的，不会静默跑错。

## 5. Nullius catalogue / CLI

| 契约 | 用在哪 |
|---|---|
| `agent.json` schema `nullius.agent/v1`，`upstream.tested == 补丁后 sha` | 运行时缓存键、证据身份 |
| `offers`：`agent.task/v1`、`agent.workspace/v1`、`agent.search/v1` | 任务/工作区/搜索能力声明 |
| `env`：`DIGITALMATE_PAGE_READ_PROXY`、`DIGITALMATE_FREE_SEARCH_KEENABLE`、`DIGITALMATE_WORKSWARM_TRAJECTORY_ENABLED` | 每次运行注入 |
| `nullius standard run --units --timeout --backend --jobs --dataset --model` | 调度参数 |
| trial 目录 `result.json`：`verifier_result.rewards.reward`、`exception_info.exception_type` | 计数、异常签名、PASS/ERROR |
| job `config.json`：`agents[0].model_name`、`n_concurrent_trials`、`standard.image`、`standard.plugged` | 证据身份 |

## 6. 看板与归档

| 契约 | 说明 |
|---|---|
| GAIA metadata parquet（165 行）在 `.gaia-cache` 下 | `board.py` 生成逐题文件 |
| `digitalmate-bench-gaia-165/v2` 运行文件 + `runs.json` 条目字段（`id/label/file/window/raw/rate/product/byType/date/commit/evidence`；release 全量轮另有可选 `report: {lines[3], tone, generated}`） | 看板读取 |
| `state/<target>/pass3.json`（`digitalmate.bench.pass3-noise/v1`，`band_pp/sigma_pp/range_pp/series[]`） | `runreport.py` 的波动判定基线；缺失时用默认 ±6pp |
| 同一天多个 run 不得复用 id（`disambiguate_id` 加 `-HHMM`） | 不覆盖 |
| release 附件 `bench-evidence-<stamp>.zip` | 一键下载 |
| OBS 路径 `digitalmate/v1/repos/openJiuwen-ai/DigitalMate/sources/<source>/runs/<archive-run-id>/attempts/1/lanes/bench/` + `manifest.json`（`digitalmate.evidence-manifest/v1`） | 私有全量证据 |

## 检查与兜底

1. **结构**：`contracts.py`（54 项）在每轮开跑前执行；失败即 `failed` 并发飞书，不进全量。
2. **行为**：2 题 canary（会真正走 Gateway 回执/事件/quick 路径）；今天这类语义变更就是它先发现的。
3. **冲突**：补丁 `git am` 失败 → `BLOCKED`，保留证据并归档。
4. **回归**：看板与日报对比上一轮 product 率，跌 ≥10pp 生成 issue 草稿。

新增/变更契约时的顺序：先改 `contracts.py` 的检查与本文档，再改 override 或补丁串。
