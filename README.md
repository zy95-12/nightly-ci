# dm-cron — DigitalMate 夜间 GAIA（main / release_v0.1.13）

> 手动/全量怎么跑：`docs/release-gaia-教程.md`。
> 后续所有定时任务都受 `docs/` 下三份规范约束（OBS 证据归档、Issue 提单、总体方案）。
> 它们是提案版本：OBS 路径以上传结果为准，自动建 Issue 默认关闭。

## 这个仓里有什么

根目录是夜景流水线本体（调度、适配器准备、证据归档、运行报告、契约守卫），
`adapter/` 是它要装进 nullius 的那块接入层——单独拎出来是为了能脱离目录树读懂和单跑。
两者是一件事的两半：`adapter/` 说话，根目录负责把它装上去、跑起来、记下来。

```
.
├── bootstrap.sh / doctor.py          装一台新机器 / 装完自检
├── paths.py                          所有路径的唯一来源（也供 shell 用）
├── run.sh / nightly.py / board.py    调度：两轮、加锁、canary、fallback、看板
├── archive.py / bundle.py / obs_put.py  证据归档（OBS 对象布局、manifest、脱敏）
├── runreport.py / passk.py            运行报告（pass@3 噪声带、任务级翻转）
├── contracts.py                       跑前契约检查：上游接口变了就先失败
├── adapter/                           装进 nullius 的接入层 + 它自己的测试
├── docs/ patches/ tests/ reports/      规范、补丁串、测试、历史报告
└── .env.example                       需要手工铺的凭证清单（env 本身不进仓）
```

两轮夜间基准，跑完自动上传看板 `https://agent-ci-infra.github.io/dashboard/boards/openJiuwen-ai/digitalmate/#bench`。

| 时间（北京时间） | 目标 | 内容 |
|---|---|---|
| 00:00 | `main` | 最新 `main` head（v3.1 架构）+ **专用 nullius 适配器（dmcat-main，无补丁串）** |
| 04:00 | `release` | 最新 `release_v0.1.13` head + Nullius 补丁串 |

每轮：GAIA validation 165 题 · 4 并发 · 单题 1800s · 模型 `deepseek-flash（DeepSeek 官方 API）`
（网关 `https://api-4-agent-ci-infra.llmbots.co/v1`，key 在 `/root/.config/nullius/settings.json`）。

## 部署到一台新机器

一条命令的路径：

```bash
git clone git@github.com:zy95-12/nightly-ci.git && cd nightly-ci
./bootstrap.sh
```

`bootstrap.sh` 做八件事，每一步都可重入（已完成的会跳过）：

1. 检查 `git` / `python3`（≥3.11）/ `docker`；
2. 在 `DM_CRON_ROOT`（默认 `~/.dm-cron`）下摊开目录，把自己挪成 `<root>/dm-cron`，
   再克隆 `nullius` 和 `DigitalMate`（`release_v0.1.13`）；
3. 在 `<root>/nullius/.venv` 里 `pip install -e .`；
4. 铺凭证骨架（`env`、`dm-nightly/token`、`settings.json`），填过的不会覆盖；
5. 由 `paths.py` 导出 `<root>/dm-cron/paths.env`，shell 入口靠它取路径；
6. 报告 GAIA 数据是否已缓存（没有的话首跑自己下，约 11M）；
7. crontab（**默认不动**，加 `--cron` 才写 `00:00 main` / `04:00 release`）；
8. **冒烟**：`run.sh release --limit 2`，走完取代码→打补丁→准备 runtime→下载 GAIA→跑 2 题→归档，
   和正式夜跑同一条路径，只是题量 1/80。凭证没铺好就跳过并告诉你缺什么。

参数：`--root DIR`（换安装位置）、`--no-smoke`、`--cron`。仓库地址可用
`DM_NULLIUS` / `DM_DIGITALMATE` / `DM_REPO` 覆盖。

装完随时自检：

```bash
python <root>/dm-cron/doctor.py          # 只读；--json 给机器看，--offline 跳过联网
```

十一项：两个仓能读、origin 在、nullius 可导入、`paths.env` 与安装一致、GitHub token、
模型网关（真发一个 1-token 请求）、OBS 凭证、看板仓写权限、docker 可用、磁盘、GAIA 缓存、
`nullius standard fit gaia`。
`FAIL` 表示夜跑会挂；`WARN` 表示能跑但降级——没有 OBS 凭证证据只留本地，没有看板写权限
就不上板，两者都不算失败。`nightly.py` 对看板 401/403 也是同样的处理：`publish skipped
(no board access)`，`state["published"] = false`，退出码不受影响。

### 手工部署（不走 bootstrap）

生产机是这种情况：代码早已在 `/root/dm-cron`，只要把路径对齐。

```bash
export DM_CRON_ROOT=/root
export DM_CATALOGUE_MAIN=/root/dmcat-main      # 老布局：catalogue 在 dm-cron 旁边
export DM_CATALOGUE_RELEASE=/root/dmcat-release
cd /root/dm-cron && /root/nullius/.venv/bin/python paths.py env > paths.env
```

`DM_CRON_ROOT=/root` + 上面几个变量，就是原来那套绝对路径的重建。另外两个老机器才需要的：

```bash
export DM_CATALOGUE_MCP=/root/dmcat-mcp         # mcp 也有自己的 catalogue
export NULLIUS_SETTINGS=/root/.config/nullius/settings.json
```

`NULLIUS_SETTINGS` 在 `HOME` 正常时可以不写；只有在 `NULLIUS_HOME` 被显式指向别处
时才需要点名。`paths.env` 里刻意**不写 `HOME`**（写的是 `DM_HOME`）——`source` 一个
文件不该顺手改掉后面所有进程的 `~/.config` 和 `~/.local`，那会让 nullius 去一个
空目录里找自己的 settings 和 GAIA 缓存。

老机器上建议把这几个变量写进 `dm-cron/.dm-env`，跑入口前 `source` 一次，比每次
export 稳妥。除此之外：

```bash
. /root/dm-cron/.dm-env                            # 上面那几个 export
cp .env.example env && chmod 600 env && $EDITOR env   # OBS_AK/OBS_SK，飞书可选

crontab -l > /tmp/cron.bak
cat >> /tmp/cron.bak <<'CRON'
0 0 * * * /root/dm-cron/run.sh main
0 4 * * * /root/dm-cron/run.sh release
CRON
crontab /tmp/cron.bak

python doctor.py
./run.sh release --limit 2
```

`cron` 调 `run.sh` 时不会带上你的 shell 环境，所以老机器要让 `run.sh` 自己 `source`
`.dm-env`（或把这几行写进 crontab 行首：`. /root/dm-cron/.dm-env &&`）。

外部依赖（不归本仓管，脚本按 `paths.py` 的位置用）：
`<root>/nullius/.venv/bin/{nullius,python}`、`<root>/dm-src`（worktree 母体）、
`<root>/dm-nightly/jobs`（约 4G/轮，会被 prune）、`~/.config/nullius/settings.json`。

所有路径来自 `paths.py` 一个文件；`.py` 和 `.sh` 都不再写绝对路径。
`DM_*` 环境变量（模型、并发、超时、保留天数、磁盘水位）仍可覆盖默认值。

## 与本仓的关系

- **进仓的**：全部 `.py`/`.sh`、`docs/` 规范、`tests/`、`patches/`、`reports/`、本 README。
- **不进仓的**：`env`（含 OBS 密钥与飞书 secret）、`state/`（2.3G 跑批产物）、`log/`、`work/`、`__pycache__`、`*.lock`。
- 生产机上的目录仍是权威副本；本仓用于备份、code review、换机重建。改动请两边都落。

## 产品环境变量（2026-11-24 起）

沙箱容器**没有直连出口**，只有 benchmark 的 egress HTTP 代理。新版产品有两个默认设置在这个网络里会坏：

| 变量 | 值 | 原因 |
|---|---|---|
| `DIGITALMATE_PAGE_READ_PROXY` | `1` | 网页读取默认“直连 + 固定地址”（ADR-0036）。没有直连时 `digitalmate_fetch_page` 对任何站点都失败，agent 只能凭记忆作答。 |
| `DIGITALMATE_WORKSWARM_TRAJECTORY_ENABLED` | `true` | WorkSwarm 的 `trajectory_ui` 默认关闭。开启后 Bee/Beebou 运行时会写 `.jiuwenswarm/.trace`（OTLP span：chat / llm.reasoning / 工具调用 / session checkpoint）。**必须在 dotenv 之前设**，所以由 `run.py` 转发。 |
| `DIGITALMATE_FREE_SEARCH_KEENABLE` | `0` | 新构建默认开启 Keenable 搜索。没有 `DIGITALMATE_KEENABLE_API_KEY` 时走公共接口，而该接口在沙箱里 DNS 不通，每次搜索都先失败。 |

适配器 `run.py` 会主动过滤掉所有 `DIGITALMATE_*`（每次 trial 视为独立实例），所以这两个变量必须：
1. 写进 catalogue `agent.json` 的 `env`（nightly.py 自动做）；
2. 由 `run.py` 显式转发到产品进程（nightly.py 在 catalogue 副本里加转发白名单，锚点缺失会直接报错）。

轨迹在 trial 结束时随临时 home 一起删，适配器会在退出前把 `state/{workswarm,bee-workswarm}/.jiuwenswarm/.trace`
复制到任务 workspace 的 `.bench-trajectories/<lane>/`（约 2–3 MB/题）。查看：

```bash
/root/dm-cron/trajectories.py --job /root/dm-nightly/jobs/release/<job> --dump /tmp/spans.jsonl
```

实测（2026-11-26）：Bee 侧 55 个 span、2.3 MB OTLP JSONL + 0.6 MB sqlite；
`workswarm`（Beebou 宿主侧）虽然开关为 true，但没有写 `.trace`，只有 `digitalmate_hive_model_call` 事件日志。

有 Keenable key 时，把 `DIGITALMATE_KEENABLE_API_KEY=...` 写进 `/root/dm-cron/env`（KEY=VALUE），
并设 `DM_SEARCH_KEENABLE=1`，nightly 会转发并启用。

## main（v3.1）专用适配器（2026-12-03 起）

上游在 11-24~11-28 之间把 `main` 重写成了 v3.1 server 架构：没有 `harness/`、没有 `.nullius/`、
没有 `engine_cli`，旧补丁串全部失效。`/root/dmcat-main/agents/digitalmate/` 是一套全新适配器：

| 文件 | 职责 |
|---|---|
| `prepare.py` | 复用 nullius 自建的 `<install>/.venv`（**Python 3.13**：`digitalmate-mobile-gateway` 要求 `>=3.13`），装 Dockerfile 的 server 包集（root`[model-gateway]` + `plugins[skills]` + beebou/composio/search/read_pdf + mobile_gateway），再按镜像 `hive` target 装 Bee 运行时：用产品自己的 builder（`plugins.workswarm_bee.adapter.runtime_patches.apply build`）从 checkout 的 hash 锁定树构建 `workswarm`+`openjiuwen` 轮子对、`--find-links` 安装 `workswarm_bee[runtime]`、`verify-installed` 校验。没有 Keenable key 时把 `web_tools.toml` 的 `provider` 切到 `keenable_public`（默认 `keenable` 无 key 会拒绝所有搜索调用） |
| `run.py` | 渲染配置用产品自己的 `scripts/bringup/run.py: home_config(hive=True, bee_search=True)`（按路径加载，CI 同款），只补 bench 专属项：loopback 监听、每 trial 独立 `data/mobile-gateway/plugin-journal`（**0700**，ADX 校验）、`/dev/shm` 短 socket root（Unix 108 字节限制）、relay endpoint + `http_allowed_host`（`http://relay:8080` 是 HTTP 非回环，Model Gateway transport 会拒绝）、`[deployment.sandbox]`。启动 `python -m server.entry --hive-bringup`，等 `/health/ready`，提交任务，停服 |
| `gateway.py` | HM-C1 WebSocket 客户端：`session.open → message.send → reply.get(完成) → message.list`；回合把任务派给 Bee 后，**等 Bee 回报继续 Home 的新消息**（同 `tests/bringup/hive_submit_probe.py` S5h 的语义），静默 45s 取最后一条 Beebou 消息，200s 无回报回落到派单确认 |

运行时线索（排障时按序查）：`agent.log`（server stderr）→ `data/harness/per_user/*/process.log`
（Bee 进程 stderr）→ `<bee>/.jiuwenswarm/logs/`（遗留 runtime 日志）→ `data/session_store/agent_service.sqlite3`
（权威 Store：`run_timelines`、`dm31_*_receipts`）→ `mobile-gateway/projection.sqlite3`（HM-C1 投影）。
调试开关：`DM_GATEWAY_TRACE=1`（gateway 消息流到 stderr）、`DM_KEEP_STATE=1`（trial 状态存到 workspace `.bench-state/`）。

**2026-12-03 main 的产品侧断点（分数被它钉死）**：Bee 的 Run 能跑（模型调用走通、harness 进程正常），
但答案在 session unload 握手处被丢弃——overlay 的 5s 卸载预算超时/出错返回 `UNKNOWN` →
harness `_release` 抛 `Refused` → 答案不提交（`dm31_bee_final_receipts` 空、Bee run 无 terminal）→
Home 永远收不到回报。另有 `activity.list` UNAVAILABLE、Home view 读取 `store_value_refused`，
所以 mobile 视图里也没有 task/activity 记录。表现为：适配器只能拿到「已交给一个 Bee……」的派单确认，
全量按 FAIL 计。修好回报链路之前 main 的分数没有参考价值；适配器本身（含等待逻辑）已按产品设计的
回报语义写好，链路一通分数即生效。

**main 不上看板（2026-12-03 起）**：回报链路修好前，main 的分数只反映「Home 直接答对」，上板会
污染趋势线，所以 `TARGETS["main"]["on_board"] = false`——每轮照常跑、照常归档 OBS、写本地
state/报告，但**不上 board、不建公开证据包**；`--force-publish` 可强制。`reports/` 目录是 main
成绩的正式出口（首份：`2026-12-03-main-v31-gaia.md`，12/165 = 7.3%）。链路修好后把 `on_board`
改回 true 即恢复。

## 文件

```
/root/dm-cron/
├── run.sh             cron 入口：按目标加锁，日志追加到 log/<target>.log
├── nightly.py         主流程（fetch → 打补丁 → prepare → 跑 → 生成看板 JSON → 上传）
├── board.py           把 job 变成看板的 digitalmate-bench-gaia-165/v2 文件（需要 pyarrow）
├── patches/<t>.mbox   Nullius 补丁串：5 个提交（适配器 + hive project workspace 绑定）
├── work/<t>/          dm-src 的 git worktree：分支 head + 补丁串，每轮重置
├── state/<t>/         每轮 state JSON（含 sha、计数、看板条目）+ latest.json
└── log/               run 日志、prepare 日志、nullius 输出
```

## 手动跑

```bash
# 全量一轮约 4 小时（agent 真的在读网页）。手动跑一定要 setsid，
# 否则会话结束会把进程一起带走（2026-11-24 10:25 就发生过一次）：
setsid nohup /root/dm-cron/run.sh release >/tmp/dm-release-run.log 2>&1 < /dev/null &

/root/dm-cron/run.sh release --limit 2 --dry-run # 冒烟：2 题，不发布
DM_MAIN_START=2026-11-23 /root/dm-cron/run.sh main --limit 2 --dry-run   # 绕过周三起跑限制
/root/dm-cron/run.sh release --units tests/regressed.txt --dry-run       # 只跑指定题目
```

cron 拉起的进程不受会话影响。

单独生成看板文件（不发布）：

```bash
/root/dm-cron/board.py --job /root/dm-nightly/jobs/release/<job> \
  --out /tmp/run.json --run-id test-1 --label "test" --target release \
  --sha <sha> --client "…" --backend "…"
```

## 补丁串漂移时怎么办

`release` 的补丁串偶尔会冲突；`main`（v3.1 起）**没有补丁串**（适配器直接讲公开的 HM-C1 API）。
规则：

- **只有 `docs/` 冲突**：自动保留上游版本继续（变更日志与跑题无关），日志会写 `patch: kept upstream for …`。
- **代码冲突**：整轮跳过，不产出假成绩，并发飞书告警；`state/latest.json` 里记 `blocked` 和冲突文件。

修复方法（在 worktree 里手动 rebase，然后导出新的 mbox）：

```bash
cd /root/dm-cron/work/main
git am --abort 2>/dev/null || true
git reset --hard refs/remotes/origin/main
git am -3 /root/dm-cron/patches/main.mbox      # 解冲突 → git add → git am --continue
git format-patch --binary --stdout refs/remotes/origin/main..HEAD > /root/dm-cron/patches/main.mbox
# release 同理；之后 /root/dm-cron/run.sh <target> --limit 2 --dry-run 冒烟
```

`run.sh` 的 worktree 每轮会 `reset --hard` + `clean -fdx`，所以修复要在**导出 mbox 之后**做，或者下次跑前重新应用。

## 回退到上次可用版本（fallback）

全量轮成功后，流水线把当时**已经打好补丁的 commit**记成 last-good：

```
state/<target>/last-good.json          # sha / date / run_id / counts / seconds / mbox_sha256
/root/dm-src refs/heads/last-good/<target>
```

（日志里是 `last-good: <sha> (pass/results)`。smoke、`--limit`、`--units` 轮永远不会改写它。）

head 出现**版本相关**失败时，会自动用 last-good 再跑一轮：

| 触发 | 说明 |
|---|---|
| `patch-conflict` | 当前 mbox 打不上 head |
| `prepare-catalogue` | 上游 adapter 锚点漂移 |
| `contracts` | 接口契约检查失败 |
| `canary` | 两题 90 秒内全挂 |
| `no-results` | 整轮没有 `result.json` |
| `mostly-error` | 0 通过且 ≥90% 任务 agent 异常 |

不触发：preflight、磁盘不足、`prepare_runtime`、git fetch 网络错误（换版本救不了）；
smoke 轮、没有 last-good、超过 `fallback_by` 截止时间（main `03:00`、release `23:00`）也不触发。
每轮最多回退一次，回退失败就按两次的原因合并告警结束。

回退**不重放 mbox**：last-good 就是补丁串上次成功应用后的 commit，直接 checkout 该 commit。
所以 mbox 后来改坏了也不影响回退；反过来，回退跑的是旧补丁串，不会带上新修复。

看板标注（不新增 dashboard 字段）：

- run id：`dm-<target>-<date>-fallback`
- label：`… @ <sha[:8]>（fallback：<原因>）`
- note：`fallback：回退到 <date> 的 <sha[:8]>（<原因>）；…`
- `classification_note` 同步说明；`state/<target>/latest.json` 里有 `attempts[]` 和 `fallback{}`
- OBS 归档落在 `attempts/2/`（第一轮没有归档产物）

关闭与手动操作：

```bash
DM_FALLBACK=0 /root/dm-cron/run.sh release          # 环境变量关闭
/root/dm-cron/run.sh release --no-fallback          # 单轮关闭
/root/dm-cron/run.sh release --fallback-to-last-good --limit 2 --dry-run --no-archive  # 强制走回退路径做冒烟
```

重新种基线（例如换了一个更可信的版本）：编辑/删除 `state/<target>/last-good.json` 后，
下一次全量成功会自动覆盖；也可以直接

```bash
cd /root/dm-cron && /root/nullius/.venv/bin/python - <<'PY'
import json, nightly
d = json.load(open("state/release/latest.json"))
nightly.record_last_good("release", nightly.STATE / "release", d["sha"], d["counts"],
                         d["board"]["id"], d["seconds"])
PY
```

main 的 fallback 基线在 2026-12-03 第一次全量（v3.1 适配器）后生效；`--fallback-to-last-good`
在无基线时 `blocked` 并说明原因。注意 main（v3.1）当前受产品侧回报链路断点影响（见上文），
低分不触发回退更稳：基线本身就是断点状态的记录。

## 证据归档（OBS）与 Issue 草稿

**规范**：`docs/obs-evidence-storage-guide.md`、`docs/bench-e2e-st-issue-creation-guide.md`、
`docs/bench-e2e-st-issue-obs-design.md` 是后续所有定时任务的约束；实现见 `archive.py`、`issues.py`。

每轮（含 blocked/broken/失败）都会：

1. 开跑前生成归档 ID（`state/<target>/archive-*/archive-run-id.txt`，UTC+UUID，重试复用）；
2. 收集证据到本地 `evidence/`：`summary.md`、`logs/`（job 日志 + 逐题 `agent.log`/`gateway.log`/`egress.log`）、
   `reports/`（`result.json`、`summary.json`、看板 JSON、逐题 result/verifier/trace、`issues/`）、
   `repro/`（README、命令、run-identity、适配器三件套、补丁串、失败题 units、任务附件）；
3. 脱敏（模型 key / GitHub token / `Bearer` / secret 赋值 / `aigw` 主机 / `/root/` 路径），
   命中统计写 `reports/redaction-report.json`，不记录值；
4. `manifest.json` 最后写：schema `digitalmate.evidence-manifest/v1`，含 `objects[]`（key/size/sha256）、
   `image`（**registry@sha256 digest**，本地 tag 会标 `missing` 并写原因）、`product_runtime`
   （DM 不是镜像，而是按源码 commit 构建的 venv + 适配器 + 补丁串）、`cases[]`、`missing[]`、`archive_status`；
5. 上传（有凭据时）：路径 `digitalmate/v1/repos/openJiuwen-ai/DigitalMate/sources/bench/runs/<archive-run-id>/attempts/1/lanes/bench/`，
   每个对象上传后**下载回来比对 SHA-256**；manifest 最后发布；
6. Issue**草稿**（不自动建单）：每个异常签名一条 + product rate 环比下跌 ≥10 点一条，写入 `reports/issues/`；
   答错的题不算缺陷。`--create-issues` 默认关闭。

凭据与客户端放 `/root/dm-cron/env`（KEY=VALUE，权限 600；`load_env_file()` 启动时读取）：

```text
OBS_AK=...
OBS_SK=...
# 或：OBS_CREDS_FILE=/etc/obs/obs_creds     （600，允许 OBS_AK/OBS_SK 或 AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY 命名）
# 或：OBS_FROM_K8S=1                        （obs_cli.py --from-k8s，需要 kubeconfig）
# 可选：OBS_CLI=/usr/local/bin/obs_cli.py   （单文件零依赖客户端，优先使用）
# 可选：OBS_BUCKET=digitalmate-ci-log  OBS_REGION=ap-southeast-1  OBS_ENDPOINT=
# 可选：OBS_SOURCE=bench|nightly            （默认 bench；跑 GitHub Nightly 的归档用 nightly）
# 可选 Keenable：DIGITALMATE_KEENABLE_API_KEY=...  DM_SEARCH_KEENABLE=1
```

上传后端（自动选择）：

1. `OBS_CLI` 存在：用文档里的 `obs_cli.py` 接口（`--bucket/--region/--creds-file|--from-k8s --quiet put/head/get`），
   每个对象失败重试 3 次（指数退避），成功后再 `head` + `get` 回来比 SHA-256；
2. 否则用系统 python 的 boto3（`BOTO3_PYTHON`，默认 `/usr/bin/python3`）：`signature_version="s3"`（V2）+ 虚拟主机寻址，
   走 `obs_put.py`（避免 nullius venv 没 boto3，也避免把密钥放进命令行）；
3. 都没有：`archive_status=failed`、`missing=[待归档：缺少 OBS 凭据…]`。

`/root/dm-cron/env` 里已配置真实 AK/SK（2026-11-28，权限 600，桶 `digitalmate-ci-log`）。此前用假凭据探测返回
`InvalidAccessKeyId`（不是 `XAmzContentSHA256Mismatch` / `VirtualHostDomainRequired`），说明 V2 + 虚拟主机配置正确；
现在每个对象上传后都会下载回本地比对 SHA-256，manifest 最后上传并同样校验。

对象结构与桶里已有的归档一致：`manifest.json`、`summary.md`、`logs/`、`reports/`（含 `digest.json`）、
`repro/`（含 `repro.json`）、以及本流水线额外的 `reports/issues/`、`reports/board.json`。

无凭据时归档只落本地，`archive_status=failed`，其余状态照常；本地证据保留 3 天
（`DM_ARCHIVE_KEEP_DAYS`）。归档失败只单独告警，**不改测试结论**，看板也不暴露私有地址。

手动归档某一轮（不发布看板）：
```bash
/root/nullius/.venv/bin/python /root/dm-cron/archive.py \
  --job /root/dm-nightly/jobs/release/<job> --target release --sha <sha> \
  --catalogue /root/dmcat-release --board-file /root/dm-cron/state/release/dm-<...>.json \
  --run-dir /tmp/evidence-test --no-upload
```

竞品（如 jiuwenswarm）用独立来源目录，不和 DM 的证据混在一起：

```bash
set -a; . /root/dm-cron/env; set +a
/usr/bin/python3 /root/dm-cron/archive.py \
  --job /root/dm-nightly/jobs/jiuwen/<job> --run-dir <archive 目录> \
  --target jiuwen --ref "jiuwenswarm@0.2.8" \
  --source jiuwenswarm --product jiuwenswarm \
  --summary-file <archive 目录>/summary.json
```

`--source` 决定 OBS 前缀（`sources/<source>/runs/<id>/…`），`--product` 决定 `summary.md`/`repro/README.md`
里的产品名；`--harness` 缺省从 job `config.json` 的 `standard.plugged` 读，`product_runtime.kind` 记为
`external-harness`（竞品不是 DM 源码构建，不能冒充 venv）。

## 接口契约与守卫

`docs/contracts.md` 列出流水线依赖的全部接口契约（产品 `.nullius` 适配器、Gateway 回执/事件协议、
观测字段、补丁触点、Nullius catalogue/CLI、看板与 OBS）。`contracts.py` 在每轮 `prepare_catalogue`
之后、构建运行时之前执行 54 项结构检查，失败直接报 `interface contract broken: <条目>`；
行为语义（如“派发回合的 answer 为 null”）仍由 2 题 canary 兜底。

## 适配器 override（产品仓库跟不上时）

产品仓库现在自带 `.nullius/agents/digitalmate/`，`prepare_catalogue()` 每次从 worktree 拷进 catalogue，
所以直接在 catalogue 里改会被覆盖。需要先于产品修复落地的适配器改动放：

```
/root/dm-cron/adapter/<target>/gateway.py   # 每次 prepare 时覆盖到 catalogue（run.py/prepare.py 仍用仓库版）
```

当前 override 解决的问题（2026-12-01，上游 `efe2dbc18` 合入后）：派发 Bee 的回合会以
`status=committed, answer=null` 立即返回，答案随后由 Bee 报告事件送达；`hive.result.get` 可能返回
`TARGET_STALE`。旧适配器把 `answer=null` 当失败（`DigitalMate completed without a final answer`），
canary 两题全挂。override 现在：接受空答案+有 task_refs 的 committed、只在有文本时更新答案、
把 `TARGET_STALE/ANSWER_CLOSED/CONFLICT` 当作竞态继续等、`done` 要求已有答案。

## 看板上的“一键下载”（公开证据包）

OBS 桶是私有的，且该账号的 `BlockPublicAccess` 禁止公开 ACL/桶策略，所以看板不能直接链到桶。
公开下载改走 **GitHub Release 附件**（`agent-ci-infra/dashboard` 的 `bench-evidence-<stamp>` 标签）：

- `bundle.py --run-dir state/<target>/archive-<ts> --tag bench-evidence-<YYYYMMDD-HHMM>`：
  打**全量** zip（含 `repro/inputs.tar.gz`，里面是任务附件 + WorkSwarm/Bee 轨迹；约 0.5 GB/轮），
  上传为 release asset（同名旧 asset 会被替换），再匿名下载一次比对 SHA-256；输出
  `bundle_url`/`bundle_bytes`/`bundle_sha256`。`--slim` 仍可排除 `inputs.tar.gz`。
- `nightly.py` 在归档成功后自动调用它，并把 `evidence` 块写进 `runs.json` 的对应条目、重新部署；
  归档失败或冒烟轮（`--limit/--units`）不建 release。
- 看板 `bench` 页在运行选择器最右侧显示「下载本轮数据 ↓」按钮（不带体积文案），只有条目带 `evidence.bundle_url` 时出现。
  公开包与私有 OBS 全量归档内容一致（OBS 另有 manifest，列出每个对象的 SHA-256）。
- 拿到 zip 后怎么读（目录、字段、raw/product 口径、单题追证据、常见误读）：
  [bench 证据包阅读教程](docs/bench-evidence-bundle-阅读教程.md) ·
  [English guide](docs/bench-evidence-bundle-guide.md)。

## 看板

- 数据分支：`agent-ci-infra/dashboard` 的 `digitalmate` 分支
- 文件：`site/data/bench/gaia-165/<run-id>.json`（v2 口径）与 `runs.json` 顶部一条
- 上传后 dispatch `deploy.yml` 触发 Pages；即使 dispatch 失败，每小时自动部署也会带上
- 一轮里 90% 以上任务都是 agent 异常（且 0 通过）时**不上传**：那说明集成坏了，不是成绩

### release 轮次的三行 report

`release` 的**全量**轮次（`--limit/--units` 冒烟轮不生成）会在看板 GAIA 区顶部多一块三行速览，
数据来自 `runreport.py`，发布时同时写入 run JSON 的 `report` 对象和 `runs.json` 条目的
`report: {lines, tone, generated}`：

1. 本轮指标：题数、PASS/FAIL/ERROR、raw、product、p50；
2. 环比上一轮全量结果：PASS/FAIL/ERROR 各桶变化 + 逐题翻转（未通过→通过、通过→未通过；
   按任务 id 对齐，ERROR/NOT_RUN 也算未通过）；
3. 波动判定：把本轮 raw 与上一轮的差值和 pass@3 实测波动带比较，给出
   `正常 / 偏大（<2×）/ 异常（>2×）`，跨版本时在行内标出 commit 变化。

波动带存在 `state/release/pass3.json`：每组“同 commit 串行三连跑”用
`runreport.py --update-pass3` 录入，`band_pp = max(组内极差, 2×合并标准差)`。
当前基线是 2026-12-01 / 12-02 两组同版本三连跑（合并 σ 2.5pp，极差 6.1pp，带 ±6.1pp）。
没有 `pass3.json` 时退回默认 ±6pp。刷新示例：

```bash
/usr/bin/python3 /root/dm-cron/runreport.py --update-pass3 --target release \
  --state-dir /root/dm-cron/state/release --series-label 2026-12-03 \
  --series-commit <patched-sha> \
  --job /root/dm-nightly/jobs/release/<t1> \
  --job /root/dm-nightly/jobs/release/<t2> \
  --job /root/dm-nightly/jobs/release/<t3>
```

单独预览某一轮的 report（不发布）：

```bash
/usr/bin/python3 /root/dm-cron/runreport.py \
  --run /root/dm-cron/state/release/dm-release-20261202-1814.json \
  --state-dir /root/dm-cron/state/release --target release
```

看板侧的渲染在 `agent-ci-infra/dashboard` 主分支的
`single-repo/static/bench/{index.html,app.js,style.css}`（`Deploy` 会把 `single-repo/static`
复制到每个 board 目录）。旧条目没有 `report` 字段时该块自动隐藏。

## 保留与磁盘

大目录已 bind-mount 到 2T 的 `/home`（2026-11-26，`/etc/fstab` 持久化，`nofail`）：

| 容器路径（不变） | 实际位置 |
|---|---|
| `/root/.local/share/nullius/standard/agents` | `/home/dm-ci/nullius-agents`（运行时，约 3G/版本） |
| `/root/dm-nightly/jobs` | `/home/dm-ci/dm-nightly-jobs`（bench job 数据） |
| `/root/nullius/jobs` | `/home/dm-ci/nullius-jobs`（历史 bench 数据） |

`nullius` 的 `data_dir()` 仍返回原路径，工具和 cron 无需改动；`findmnt` 可核对。`/` 只剩代码、日志与证据包。

- agent 运行时：保留最新 2 个（每个约 3.2G），12 小时内新建的不动；
  **没有 `.digitalmate-runtime-ready` 的失败安装目录一律删**（可重建，失败一次会留 1–3G）
- prepare 失败时自动删除本次半成品目录
- job 原始数据：每目标保留 3 天（`DM_KEEP_DAYS`）
- 每轮 prepare 前做磁盘预检：低于 `DM_DISK_MIN_GB`（默认 5G）先清失败运行时与过期 job，
  仍不够只保留最新 1 个运行时再试，还不足就 `blocked` + 飞书告警，不会撞到 ENOSPC
- 磁盘紧张时优先清 `/root/.local/share/nullius/standard/agents/digitalmate/` 下的旧目录（可重建）

## 回归记录：2026-11-24 release 只有 42/165（25.5%）

20 号同一套 release + 集成是 90/165（54.5%）。差异不是补丁，是**产品侧默认值 + 缺失的产品环境变量**：

1. `DIGITALMATE_PAGE_READ_PROXY` 没设 → 页面读取全部失败，165 条最终答案里 61 条直接写“这轮没有可用网络”。
2. 新 release head 把 Keenable 设为默认搜索源；没有 key，公共接口在沙箱里 DNS 不通，332 次搜索全部先失败再回退。
3. 上一轮能跑到 54.5%，是因为旧 catalogue 的 `run.py` 手工加过页面读取的开关（随后被每晚从 `.nullius` 刷新覆盖掉）。

修复后做对照：取 12 个“20 号通过、24 号失败”的题重跑 → **11/12 通过**。详见上面的“产品环境变量”。

## 已知问题

**main（2026-12-03 起）**：v3.1 适配器全链路已通（首次全量 12/165 = 7.3% 已上板），但产品侧
Bee 回报链路断（session unload 5s 预算 → `Refused` → 答案不提交、Home 收不到回报；另有
`home view read: store_value_refused`、`activity.list` UNAVAILABLE）。在产品修好回报链路前，
main 的分数只反映「Home 直接答对」的题，没有版本间比较意义。详见
`reports/2026-12-03-main-v31-gaia.md`。适配器侧等待逻辑已就位，链路一通分数即生效。

**（历史）main A31 中间态（2026-11-23~12-02）**：harness 仍调用已删除的
`ModelGatewayProxy.post_json`，冒烟两题 35s `NonZeroAgentExitCodeError`。v3.1 重写后此问题不复存在。


## pi-bench

一个 unit = 整个 persona（20 题）。慢 persona（如 researcher）20 题约 70 分钟，`--timeout agent=3600` 会把 unit 切断且不出分；因此固定用 `--timeout agent=7200 --timeout score=3600`。
