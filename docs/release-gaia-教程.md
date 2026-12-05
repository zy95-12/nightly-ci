# 跑 DigitalMate release_v0.1.13 + GAIA（当前可用流程）

> 适用：本机 `/root`，2026-11-25 验证通过（92/165 raw，61.3% product）。
> 目标：把 `release_v0.1.13` 最新 head 打上 Nullius 补丁串，在 GAIA validation 165 上跑 4 并发。
> 相关规范：`/root/dm-cron/docs/` 下三份（OBS 证据归档、Issue 提单、总体方案）。

## 0. 一句话版本

```bash
# 冒烟（2 题，不发布看板，约 3~5 分钟）
/root/dm-cron/run.sh release --limit 2 --dry-run

# 全量（165 题，约 2.5~3 小时，跑完自动发布看板 + 归档）
setsid nohup /root/dm-cron/run.sh release >/tmp/dm-release-run.log 2>&1 < /dev/null &
```

全量**一定**用 `setsid`：普通后台进程会随登录会话结束被回收（11-24 就丢过一轮）。

## 1. 它到底在跑什么

| 项 | 值 |
|---|---|
| 源码 | `openJiuwen-ai/DigitalMate` 的 `release_v0.1.13` head |
| 补丁串 | 5 个提交（`.nullius` 适配器 + hive project workspace 绑定），`/root/dm-cron/patches/release.mbox` |
| 基准 | GAIA validation 165 题（`gaia-validation`） |
| 后端 | Nullius `standard run` · Docker container，每题独立容器 + relay |
| 并发 | 4（`-j 4`） |
| 单题上限 | `--timeout agent=1800`，适配器 `submit_task` 600→1800 |
| 模型 | `deepseek-flash`（**小写**，大写网关会 422） |
| 网关 | `https://api-4-agent-ci-infra.llmbots.co/v1`，key 在 `/root/.config/nullius/settings.json` |
| 产品环境 | `DIGITALMATE_PAGE_READ_PROXY=1`、`DIGITALMATE_FREE_SEARCH_KEENABLE=0` |

最后一行是 11-24 那次掉到 42/165 的根因：沙箱没有直连，网页读取必须走运营方代理；新版默认开的 Keenable 没有 key 又走不了代理。缺了这两个变量，agent 只能凭记忆答。

## 2. 前置检查（30 秒）

```bash
# 模型网关活着
/root/nullius/.venv/bin/python - <<'PY'
import json, urllib.request
s=json.load(open('/root/.config/nullius/settings.json'))
body=json.dumps({"model":"deepseek-flash","messages":[{"role":"user","content":"hi"}],"max_tokens":1}).encode()
req=urllib.request.Request(s['MODEL_API_URL'].rstrip('/')+'/chat/completions', data=body,
    headers={"Authorization":"Bearer "+s['MODEL_API_KEY'],"Content-Type":"application/json"})
print("HTTP", urllib.request.urlopen(req, timeout=60).status)
PY

# 运行时与目录
ls /root/nullius/.venv/bin/nullius /root/dmcat-release/agents/digitalmate/agent.json
df -h /root | tail -1        # 建议 ≥8G 可用
```

## 3. 推荐：用 nightly 流水线（自动补丁 + 准备 + 跑 + 看板 + 归档）

`run.sh` 做六件事：拉分支 head → `git am` 打补丁（文档类冲突自动保留上游）→ 更新 catalogue 与适配器 →
`prepare.py` 构建产品运行时 → 跑 GAIA → 生成 v2 看板数据并上传 → 生成 OBS 证据包与 Issue 草稿。

```bash
# 常用参数
/root/dm-cron/run.sh release --limit 2 --dry-run    # 冒烟：2 题，不发布
/root/dm-cron/run.sh release --dry-run              # 全量但不发布看板
/root/dm-cron/run.sh release --no-archive           # 不生成证据包
/root/dm-cron/run.sh release --no-upload            # 生成证据包但不上传 OBS
/root/dm-cron/run.sh release --no-canary            # 跳过 2 题健康检查
/root/dm-cron/run.sh release --units ids.txt        # 只跑指定题（一行一个 uuid）
```

建议先 `--limit 2 --dry-run` 确认产品能答（健康检查也会挡：两题 90 秒内双双异常就跳过全量）。

## 4. 手动跑（不想要 nightly 的编排时）

```bash
# 4.1 取 head 并打补丁
cd /root/dm-src
TOKEN=$(cat /root/dm-nightly/token)
AUTH="Authorization: Basic $(printf 'x-access-token:%s' "$TOKEN" | base64 -w0)"
git -c http.extraheader="$AUTH" fetch --depth 1 origin \
  +refs/heads/release_v0.1.13:refs/remotes/origin/release_v0.1.13

git worktree add --detach /root/dm-cron/work/release refs/remotes/origin/release_v0.1.13 2>/dev/null || true
cd /root/dm-cron/work/release
git reset -q --hard refs/remotes/origin/release_v0.1.13 && git clean -qfdx
git am -3 --keep-cr --committer-date-is-author-date /root/dm-cron/patches/release.mbox
SHA=$(git rev-parse HEAD)
git update-ref refs/heads/nightly/release "$SHA"     # 让 prepare.py 能从本地仓库取到这个 commit
echo "built $SHA"

# 4.2 更新 catalogue（固定 commit、继承端口证明、注入两个环境变量、转发 patch、放宽适配器超时）
#     正常用 run.sh 时这步是自动的；手动跑可直接复用 nightly 的函数：
/root/nullius/.venv/bin/python - <<'PY'
import sys; sys.path.insert(0, '/root/dm-cron')
import nightly as N
sha = N.run(["git","-C","/root/dm-cron/work/release","rev-parse","HEAD"], quiet=True).stdout.strip()
cat = N.prepare_catalogue("release", N.TARGETS["release"], sha)
N.prepare_runtime("release", cat)
print("catalogue:", cat)
PY

# 4.3 跑 GAIA
export NULLIUS_CATALOGUE=/root/dmcat-release
/root/nullius/.venv/bin/nullius standard fit gaia | grep -i digitalmate   # 应显示 ✓
/root/nullius/.venv/bin/nullius standard run gaia digitalmate \
  --dataset gaia-validation --model deepseek-flash \
  --provider custom --backend container -j 4 \
  --timeout agent=1800 \
  --jobs /root/dm-nightly/jobs/release --name manual-$(date +%m%d-%H%M)
```

手动跑完不会自动发看板；需要的话：

```bash
/root/nullius/.venv/bin/python /root/dm-cron/board.py \
  --job /root/dm-nightly/jobs/release/<name> \
  --out /root/dm-cron/state/release/dm-release-$(date +%Y%m%d).json \
  --run-id dm-release-$(date +%Y%m%d) --label "$(date +%F) · release_v0.1.13（手动）" \
  --target release --sha "$SHA" \
  --client "digitalmate release_v0.1.13 + nullius patch (${SHA:0:12})" \
  --backend "Nullius standard · 4 并发 · 单题 1800s · deepseek-flash"
```

## 5. 看进度

```bash
# 已完成题数 / 当前状态
grep -c "state=done" /root/dm-cron/log/release-nullius.log
tail -3 /root/dm-cron/log/release-nullius.log

# 实时成绩
cd /root/dm-nightly/jobs/release/<job>
python3 - <<'PY'
import json, glob, collections
c = collections.Counter()
for p in glob.glob('*/result.json'):
    d = json.load(open(p))
    r = (d.get('verifier_result') or {}).get('rewards', {}).get('reward')
    e = (d.get('exception_info') or {}).get('exception_type')
    c['PASS' if r == 1.0 else ('ERROR' if e else 'FAIL')] += 1
print(dict(c), "raw", c['PASS'], "/", sum(c.values()))
PY
```

## 6. 结果在哪

| 产物 | 位置 |
|---|---|
| 看板 | `https://agent-ci-infra.github.io/dashboard/boards/openJiuwen-ai/digitalmate/#bench` |
| 看板 v2 数据 | `/root/dm-cron/state/release/dm-release-YYYYMMDD.json` |
| 每轮状态 | `/root/dm-cron/state/release/YYYYMMDD-HHMM.json` 与 `latest.json` |
| job 原始数据 | `/root/dm-nightly/jobs/release/<job>/`（逐题 `agent/`、`verifier/`、`workspace/`） |
| 证据包 | `/root/dm-cron/state/release/archive-*/evidence/`（`summary.md`、`manifest.json`、`logs/`、`reports/`、`repro/`） |
| 运行日志 | `/root/dm-cron/log/release.log`、`release-nullius.log`、`prepare-release.log` |

参考成绩（165 题，4 并发，1800s）：

| 轮次 | raw | product |
|---|---|---|
| 2026-11-20（release + 集成） | 90/165 (54.5%) | 65.2% |
| 2026-11-24（缺环境变量） | 42/165 (25.5%) | 27.8% |
| 2026-11-25（修复后） | **92/165 (55.8%)** | **61.3%** |

## 7. 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `patch conflict ... in harness/...` | 上游改了同一处。代码冲突会整轮跳过并飞书告警；按 README「补丁串漂移」重新 rebase 并导出 `patches/release.mbox` |
| 大量答案写“没有可用网络” | 缺 `DIGITALMATE_PAGE_READ_PROXY=1`；检查 catalogue `agent.json` 的 `env` 和 `run.py` 的转发白名单 |
| `model not found` / 422 | 模型名必须小写 `deepseek-flash` |
| 两题 90 秒内双双 `NonZeroAgentExitCodeError` | 产品起不来，canary 会跳过全量；看 `job/*/agent/agent.log` |
| 单题 1800s 超时 | 正常长尾；11-25 全量 p95 约 764s、最长 958s，不必调参 |
| 磁盘紧张 | `state/*/archive-*` 保留 3 天；旧 runtime 保留 2 个；可手动清 `~/.local/share/nullius/standard/agents/digitalmate/<旧hash>` |
| 归档 `archive_status=failed` | 本机还没有 OBS 凭据；证据在本地，见 README「证据归档」 |

## 8. main 为什么不能照这个跑

截至 2026-11-25，`main` 有两处产品侧问题：补丁串 0001 在 `hive_home_trial.py` 等处冲突；
且 `hive_beebou_model.py` 仍调用已被删除的 `ModelGatewayProxy.post_json`。
补丁重做也跑不通，等产品把 gateway 迁移完再一起 rebase。
