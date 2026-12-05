# DigitalMate 测试证据 OBS 存储格式与手工操作教程

状态：2026-11-24 的归档格式提案及手工操作教程，供提单人、Nightly 维护者和 Bench Agent 讨论使用。此规范尚未在 Nightly 或 Bench 中自动实施；本文命令也未在本次任务中运行。Bench 实际运行标识与文件由 Bench Agent 按现场补齐。

## 1. 桶与对象格式

- 桶：`digitalmate-ci-log`；地域：`ap-southeast-1`；私有桶。
- 对象地址形式：`obs://digitalmate-ci-log/<object-key>`。这是存储标识，不是无需登录就能访问的网页链接。
- 所有日志、报告、截图、复现脚本及执行身份按一次真实运行归档；容器镜像以实际运行 digest 去重，并由运行清单引用。App 安装包若是复现所需，作为 `repro/` 中的受控文件记录 hash，不能将它误称容器镜像。
- 发起人先确认有桶/前缀使用权；公开 Issue 仅放脱敏摘要及逻辑地址，读取私有对象需另行授权。

### 1.1 固定路径提案

```text
digitalmate/v1/
├── repos/openJiuwen-ai/DigitalMate/
│   └── sources/<source>/runs/<archive-run-id>/attempts/<attempt>/
│       └── lanes/<lane>/
│           ├── manifest.json          # 最后发布：对象清单及身份
│           ├── summary.md             # 本次结果、故障及复现状态
│           ├── logs/                  # 脱敏日志
│           ├── reports/               # 报告、结构化结果、截图（已脱敏）
│           └── repro/                 # README、脚本、配置和允许分享的输入
└── images/sha256/<image-digest>/
    └── image.oci.tar                  # OCI archive；如实标记实际格式
```

`<source>` 是实际执行系统的稳定名称，例如 `nightly`，或由 Bench Agent 定义的名称；**不假设 Bench 使用 Nightly，也不要求 Bench 有 GitHub run ID**。`<archive-run-id>` 有可信唯一运行 ID 时可使用原 ID；没有时按第 1.3 节在归档开始前生成并持久化，不能伪称原系统 run ID；`<attempt>` 用真实重试编号，无此概念则记 `1` 并在清单标明是归档编号。`<lane>` 可选 `st`、`st-live-wire`、`st-component`、`e2e`、`bench`、`report`；未知或其他 lane 先由维护者登记。各段只使用字母、数字、`-`、`_`、`.`，禁止空值、`.`、`..`、斜杠及敏感信息。不同 run/attempt 不覆盖；一个 lane 一个写入方。

例如（示例 ID 并非真实已上传对象）：

```text
obs://digitalmate-ci-log/digitalmate/v1/repos/openJiuwen-ai/DigitalMate/sources/nightly/runs/123456789/attempts/1/lanes/st/manifest.json
```

一次运行有多个 case 时，可在 `logs/<case-id>/` 和 `repro/<case-id>/` 分组，由 lane manifest 指明 case 与对象对应关系；不要把其他 case 的日志误认为目标 case 的证据。后续 Issue 关联的长期保全区和生命周期尚需桶 owner 确定，在此之前不要承诺永久保存。

### 1.2 文件清单 `manifest.json`

下面是格式示例，`<...>` 全部替换成真实值；没有的写 `null` 和缺失原因，不填猜测值。`sha256` 是**文件内容**的 hash；镜像 digest 是 registry 中的镜像身份，两者含义不同。不要把 OBS ETag 当作 SHA-256。

```json
{
  "schema": "digitalmate.evidence-manifest/v1",
  "repository": "openJiuwen-ai/DigitalMate",
  "source": "<实际执行来源>",
  "run_id": "<归档运行ID>",
  "source_run_id": "<执行系统原始运行ID；没有则null>",
  "run_id_origin": "<source|generated>",
  "attempt": "<真实重试编号或归档编号>",
  "lane": "<st|e2e|bench|其他登记值>",
  "run_url": "<运行记录链接或null>",
  "created_at_utc": "<ISO-8601 UTC时间>",
  "source_commit": "<完整commit SHA或null>",
  "test_status": "<passed|failed|blocked|skipped|unknown>",
  "reproduction_status": "<verified|not_verified|blocked>",
  "archive_status": "<complete|partial>",
  "cases": ["<实际case或task ID>"],
  "image": {
    "registry_reference": "<实际registry地址@sha256:...或null>",
    "obs_key": "<实际镜像归档key或null>",
    "archive_format": "<oci-archive|docker-archive|unknown>",
    "archive_sha256": "<归档文件hash或null>",
    "status": "<available|missing|not_applicable>",
    "reason": "<未归档原因或null>"
  },
  "objects": [
    {"key": "<完整object-key>", "purpose": "log", "size_bytes": 1234, "sha256": "<文件hash>"},
    {"key": "<完整object-key>", "purpose": "repro-readme", "size_bytes": 567, "sha256": "<文件hash>"}
  ],
  "missing": ["<未收集或未归档的对象及原因；没有则空数组>"]
}
```

`complete` 仅在本次要求的对象都已上传、读取校验通过且清单真实完整时使用。缺镜像或其他必要证据时写 `partial`；无法发布清单时在运行摘要和 Issue 中写 `归档失败`，不能用空清单冒充成功。Bench 的 task、数据、grader、模型、trial、seed、baseline 和隔离情况可放在 summary/repro 中，并由 Bench Agent 提出需进入结构化清单的字段。

### 1.3 Bench 没有 run ID 时如何编号

Bench 每次**完整执行开始前**生成一个归档 ID，例如 `20261124T160000Z-550e8400-e29b-41d4-a716-446655440000`（UTC 时间 + UUID；示例值不是实际运行记录）。它是归档系统创建的 ID，不代表 GitHub run ID 或 Bench 原生 ID。保存到本次独立工作目录的 `archive-run-id.txt`，写入执行日志、summary 和 manifest；后续上传、重试、补传使用同一个值，不因重试生成新 ID。一次新执行必须生成新 ID；并发执行各用独立工作目录，不能共用一个可覆盖的文件。原执行系统如有 ID，另填 `source_run_id`；没有就为 `null`。中途启动归档但原 ID 已丢失时，生成新的归档 ID 并记录它仅用于补归档，不能推断原运行身份。

下面仅为本地生成 ID 的示例，不触发 Bench 或上传：在每次运行新建且受本次运行独占的目录中执行。`python3` 应为 Python 3；生成后脚本及调用方传递同一 ID。

```sh
python3 - <<'PYID'
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
p = Path('archive-run-id.txt')
value = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + str(uuid4())
with p.open('x', encoding='utf-8') as f:
    f.write(value + '\n')
print(value)
PYID
```

`open('x')` 防止覆盖已有 ID；如进程崩溃后补传，读原文件，不重新运行生成命令。`attempt` 是实际测试重试或人工补归档编号，上传重试仍使用同一 attempt；不得把一批新跑的全量 Bench 冒充原执行的同一次尝试。原始执行日志缺失或身份无法关联时如实标记。

### 1.4 每晚全量 Bench 与 Nightly 都要归档

| 每晚执行 | 归档身份 | 至少上传 | 完成判断 |
| --- | --- | --- | --- |
| 独立全量 Bench | `sources/bench/runs/<archive-run-id>/attempts/<n>/lanes/bench/`；无需 GitHub | 全量结果/汇总、各任务及 trial 结果、日志、实际输入或受许可引用、grader/模型/数据版本、复现说明和脚本、实际镜像引用及归档 | 执行结束或失败后收集已有数据；manifest 最后写入，缺失项、未运行项明确标识 |
| Nightly | `sources/nightly/runs/<真实run-id>/attempts/<n>/lanes/<lane>/` | 实际执行的 ST、E2E、live-wire、component、报告、截图、日志、复现材料及实际镜像引用；其他 lane 按真实配置记录 | 每 lane 分别归档并报告；没有启动、被取消或 runner 丢失的 lane 不声称完成 |

Bench 不依赖 GitHub workflow 才上传：由实际的每晚 Bench 启动脚本或其可信包装器创建/复用归档 ID，运行结束后无论通过或失败尝试收集并上传；提前中断或机器失联需由恢复任务按原 ID 补传，不能保证强杀后仍能自动执行。Nightly 由自身 workflow 的各 lane 归档。两者可引用相同 digest 的去重镜像，但分别保存各自 manifest、执行身份和结果，不互相覆盖。

每个晚间任务需在运行摘要或监控入口展示测试状态和 OBS 归档状态、manifest 路径；上传失败单独可见并重试，不能把测试结论改成通过或掩盖失败。现阶段以上是实施要求，不表示定时上传已经配置；由 Bench Agent 核实当前定时触发方式、实际目录、全量范围、上传权限和补传机制并补充具体命令。

## 2. 上传前准备

1. 确认实际 run、case、源码 SHA、实际镜像 digest、设备和环境。确认数据集许可、镜像及脚本可保存和共享。
2. 在受控工作目录中准备只包含本次证据的 `summary.md`、`logs/`、`reports/`、`repro/`。`repro/README.md` 至少描述前置条件、实际入口、固定输入、命令、预期、已观察结果、依赖和资源隔离。不要包含密钥。
3. 审阅并脱敏日志、截图、transcript、脚本和配置；无法安全处理的文件不上传，在 missing 记录原因。OBS 是私有桶，仍不得直接存放凭证或无授权的用户数据。
4. 下面示例使用用户提供教程旁的 `obs_cli.py` 和已有授权的环境变量 `OBS_AK` / `OBS_SK`。本机已有获准的 Kubernetes 凭证读取方式时，可按原教程使用 `--from-k8s`；CI 应使用专用最小权限身份，不默认读取整个集群 Secret。不要回显、写入命令行参数、提交或分享密钥。

此脚本的 `put` 和 `get` 会把整个对象读入内存，且没有这里所需的原子防覆盖、分片上传或断点续传保障。**只用于适合本机内存的小文件手工示例；大日志包和镜像应使用经验证的支持大文件/分片的 OBS 客户端。** 本文不声称该脚本支持大镜像。工具/签名及权限以环境实测为准，避免同时向同一 key 写入。

## 3. 小文件上传、验证和下载示例

以下以本机 macOS shell、已脱敏文件、已获得授权为前提；使用时逐项替换真实值。`OBS_CLI` 必须指向可用脚本；在其他机器先由维护者提供该脚本或经验证的等效工具。示例只写唯一 run 前缀，**不要复制示例 ID 到真实运行**。

```sh
OBS_CLI='/Users/hwz/.zcode/workspace/896859f7-a657-41ec-a547-07fd5c531614/obs_cli.py'
OBS_SOURCE='<实际来源>'
OBS_RUN='<真实运行ID或已持久化的归档ID>'
OBS_ATTEMPT='<实际attempt或归档编号>'
OBS_LANE='<实际lane>'
OBS_PREFIX="digitalmate/v1/repos/openJiuwen-ai/DigitalMate/sources/${OBS_SOURCE}/runs/${OBS_RUN}/attempts/${OBS_ATTEMPT}/lanes/${OBS_LANE}"

# 按上述路径规则核验每个变量，并确认目录不与已有运行冲突。
# ./summary.md、./logs/test.log、./repro/README.md 均为事先脱敏的实际文件。
shasum -a 256 ./summary.md ./logs/test.log ./repro/README.md
wc -c ./summary.md ./logs/test.log ./repro/README.md

python3 "$OBS_CLI" put ./summary.md "$OBS_PREFIX/summary.md" --content-type text/markdown
python3 "$OBS_CLI" put ./logs/test.log "$OBS_PREFIX/logs/test.log" --content-type text/plain
python3 "$OBS_CLI" put ./repro/README.md "$OBS_PREFIX/repro/README.md" --content-type text/markdown
```

每个实际文件单独上传；保留其完整相对路径，附带脚本、配置、报告等，不能只上传 README 就称为复现包。上传后下载到**新的临时路径**，比较本地和下载文件的 SHA-256；对每个对象重复。`head` 只帮助查看元数据，不能单独证明内容完整。

```sh
python3 "$OBS_CLI" head "$OBS_PREFIX/logs/test.log"
OBS_CHECK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/digitalmate-obs-check.XXXXXX")
python3 "$OBS_CLI" get "$OBS_PREFIX/logs/test.log" "$OBS_CHECK_DIR/test.log"
shasum -a 256 ./logs/test.log "$OBS_CHECK_DIR/test.log"
# 人工或脚本确认两行 hash 一致；校验完安全清理含敏感数据的临时目录。
```

全部对象核对后，根据第 1.2 节制作 `manifest.json`，填写真实 key、文件字节数、SHA-256、测试及归档状态，再上传并下载核对：

```sh
shasum -a 256 ./manifest.json
python3 "$OBS_CLI" put ./manifest.json "$OBS_PREFIX/manifest.json" --content-type application/json
python3 "$OBS_CLI" get "$OBS_PREFIX/manifest.json" "$OBS_CHECK_DIR/manifest.json"
shasum -a 256 ./manifest.json "$OBS_CHECK_DIR/manifest.json"
```

本脚本的 PUT 可能覆盖已有 key，不能提供条件写入保障。手工操作必须预先协调独占前缀；网络超时结果未知时，先读取并校验既有对象，内容一致才视为成功；冲突或无法判定时停止并找维护者，不能直接重传覆盖。生产自动化需要条件写入或经验证的不可变发布机制；HEAD 后 PUT 存在竞争，不能当成原子防覆盖。

## 4. 镜像如何归档

1. 从**实际运行的部署/容器运行时**取得镜像 registry 引用与 digest，记录平台和源码构建来源。部署配置中的 tag 不足以证明实际镜像；不能取得 digest 时记录 `unknown`。
2. 在获授权环境中按该 digest 获取对应平台镜像，核对其来源；不要随意导出本地同名 `latest`。使用经验证的镜像工具导出并验证归档格式及平台。OCI archive 和 `docker save` 的 Docker archive 不一定相同：若实际导出 Docker archive，则使用 `image.docker.tar` 并在 manifest 的 `archive_format` 写 `docker-archive`，不能命名成 OCI archive 冒充格式。
3. 计算归档文件 SHA-256 和字节数，按 `images/sha256/<digest>/` 上传；镜像 digest 与归档文件 SHA-256 分别记录。大文件须使用支持分片、适当重试及恢复的已验证客户端，不使用上节小文件脚本。
4. 下载或用经验证的端到端校验方式核对归档内容与 SHA-256，并验证归档可被预期工具加载、平台和镜像身份符合记录。在 run manifest 中引用镜像对象；任何步骤未验证都要标记 `missing` / `partial` 和原因。复用已有 digest 对象时先确认格式、hash、授权及生命周期，不能覆盖。

镜像的具体导出、上传命令依实际运行时、registry 认证和客户端确定；Bench Agent / Nightly 维护者应补充已在目标环境验证的命令。源镜像已消失、不可导出或许可不允许时，保留实际 digest 和缺失原因，不宣称可完整复现。

## 5. 在 Issue 里引用

在 Bug report 的 **Additional Information** 填写以下内容，实际地址以真实上传结果为准：

```text
执行来源 / 原始运行ID（可为空）/ 归档ID / attempt / lane：<真实值>
OBS manifest：obs://digitalmate-ci-log/<实际key>
日志：<实际key>；SHA-256：<hash>
复现说明和脚本：<实际key>；SHA-256：<hash>
实际运行镜像：<registry>@sha256:<digest>
OBS 镜像归档：<实际key 或 未归档及原因>；归档 SHA-256：<hash 或 未知>
归档状态：<complete / partial / failed>
复现状态：<已验证 / 未验证 / 受阻>
访问方式：<受控只读授权入口或负责人，不包含凭证>
```

私有桶逻辑地址不能代替已授权访问；如未上传，填写 `待归档`。对外公开的 Issue 不放未经脱敏的内容或长期可用的签名 URL。

## 6. 待自动化落地

Nightly 需要跨 Windows/macOS/Linux 的上传、manifest 发布、失败状态和读取验证，并同步迁移 report、历史复核和看板消费者；目录、访问策略、保留期限与版本兼容由维护者评审。Bench Agent 负责按实际运行方式接入同一证据约定、补全参数与命令，不依赖 Nightly。提单教程和相关方案见：[Issue 创建教程](bench-e2e-st-issue-creation-guide.md)、[总体方案](bench-e2e-st-issue-obs-design.md)。
