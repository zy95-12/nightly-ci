# Bench / E2E / ST 缺陷提单与 Nightly OBS 证据归档方案

状态：讨论草案；日期：2026-11-24；核对源码：`decd0a60b13dc7917a82ccb582287b169384e83e`。本文是目标设计，不表示相关能力已经实现、验证或部署。本文在 `digitalmate/` 工作目录内便于讨论；实施时按仓库协议迁入正式文档位置。

> 2026-11-24 补充：用户说明当前实际 Bench 并非由 Nightly 运行。下文关于源码中 Nightly 调用 bench.yml 的描述只反映所检查 revision 的工作流定义，不代表实际 Bench 运行方式；Bench 的入口、路径和复现流程待 Bench Agent 按实际情况修订。提单教程见 [Issue 创建教程](bench-e2e-st-issue-creation-guide.md)。

## 1. 目标与范围

1. 让人工或 Agent 为 Bench、E2E、ST 的真实失败生成结构化 Bug Issue：关联不可变版本、镜像、日志、可执行复现入口和证据；证据不完整时如实标记，不编造可复现结论。
2. 将 Nightly 各 lane 的证据、报告、复现材料统一保存到香港私有 OBS 桶，提供可推导的固定路径、完整性校验与检索方式，避免依赖已满的 GitHub Actions artifacts。
3. 保留现有各测试的参与者、断言和门禁；分别呈现测试结论、归档状态和复现状态。修复 Nightly 汇总报告、历史复核及看板消费链路。
4. 本期提出规范和实施计划；每晚独立全量 Bench 和 Nightly 均需上传 OBS，具体代码、凭证配置、桶策略、Issue 创建、部署和真机执行均未实施。独立 `eval.yml` 的归档迁移及其历史 baseline 读取不自动纳入本期，但盘点共享组件和配额，后续单独迁移；独立调用的 `bench.yml` 需要同时兼容 OBS，因为 Nightly 复用它。

## 2. 已核对的现状与边界

- `nightly.yml` 在 Windows 设备上通过 `scripts/run-digitalmate-device-st.ps1` 执行 ST，在 macOS/配置的 runner 执行 E2E，通过 reusable `bench.yml` 执行 PAST/Pi/Vita/GAIA/VibeLife。其证据、E2E performance、profiling、复核结果和汇总报告分别上传 Actions artifacts。原始 ST、E2E、Bench 报告由 report job 下载再合成。
- `case-review` 从历史 run 下载 E2E artifact 并核对来源与 SHA-256；迁移时不得绕过这些绑定。历史 run 可能仍仅在 Actions，必须保留明确的历史读取路径。
- `digitalmate-st-live-wire` 和 `digitalmate-st-component` 有独立结果；目前 report 的 `needs` 和下载范围不包含它们。实施时需把它们加入完整报告，并为 skipped/cancelled/缺证据分别留痕，不能把缺失当通过。
- 既有文档指出 ST 看板采集 `digitalmate-st-*`，E2E 性能看板采集 `e2e-performance-*`，Bench 看板消费报告；这些下游可能位于其他仓库，实施前须确认当前实际部署和权限，不能仅改生产端。
- 普通 Bug form 要求环境、版本、最小例子和截图，但没有机器可校验的证据包/版本字段；截图一律必填也不适合所有纯服务端 Bench 缺陷。新表单与现有仓库 Issue Form/标签规则兼容，避免破坏通用表单。
- OBS 教程提供私有桶 `digitalmate-ci-log`、区域 `ap-southeast-1`，地域 endpoint 为 `https://obs.ap-southeast-1.myhuaweicloud.com`。教程中的本机脚本和凭证读取方法是历史实测记录，不代表三个 runner、看板和 GitHub 环境已经具备访问权限。教程提示 boto3 上传需验证 V2 签名、虚拟主机地址，不能假设任意 S3 客户端配置可用。

## 3. Bench 能否直接复用 ST

**结论：复用采集协议、归档组件、问题建模与已验证的执行基础设施；不把 Bench 的结果或原始任务直接改写为 ST 通过。** Bench 涉及数据集/任务生成、grader、多个 trial、模型与统计；设备 ST 的功能断言和参与者不同，同样的后端也不意味着测量等价。

| 原始失败 | 可生成的复现 | 前提与限制 |
| --- | --- | --- |
| 确定性协议/业务行为，能转成稳定输入与可机械断言 | 候选 ST 回归用例，引用原 Bench task/trial | 验证真实 ST 调用路径、状态、断言与原失败等价；经过 owner 审核；原 Bench 仍保留 |
| UI/权限/安装/用户旅程 | 候选 E2E，或使用已有 eval workflow adapter | 保留实际设备、截图和控制来源；不能从 headless replay 宣称设备通过 |
| 评分、模型输出质量、统计退化、多 trial/延迟 | 原 Bench 最小 task 重跑和 grader，对比 baseline | 固定数据、task、grader、seed（可用时）、模型配置、trials、隔离及指标；明确模型非确定性 |
| 仅重放 transcript | eval replay | 仅证明 grader/harness 行为，不证明线上模型或设备复现 |

流程：先自动提取失败 task ID、trial、输入引用、输出/评分、断言、异常及实际参与者，生成 Bench 原生复现描述；再由规则识别可转换项，输出 ST/E2E **候选**及差异清单，人工确认并在对应真实入口运行后才标记已复现。提取不到数据、原任务不可分发、模型或外部环境不可固定时，标记 `partial`/`blocked`，写明原因；不能自动声称可复现。`tests/eval` 已有 workflow adapter，可复用现有 E2E owner，不暗示已有 ST adapter。Bench 上游数据实际 revision/hash 目前并非全部固定，须新增采集/固定策略，并遵守许可。

## 4. 统一 OBS 对象地址

以 repository + 执行来源 + 归档运行 ID + attempt + lane 为稳定身份，不使用会漂移的 `latest` 作为证据身份。Nightly 可使用真实 GitHub run ID，独立 Bench 可使用生成的归档 ID；attempt 为正整数，lane 为受控枚举。示例：

```text
obs://digitalmate-ci-log/digitalmate/v1/repos/openJiuwen-ai/DigitalMate/
  sources/nightly/runs/123456789/attempts/1/
    lanes/st/manifest.json
    lanes/st/summary.json
    lanes/st/evidence.tar.gz
    lanes/st-live-wire/manifest.json
    lanes/st-component/manifest.json
    lanes/e2e/manifest.json
    lanes/e2e/evidence.tar.gz
    lanes/e2e/performance.json
    lanes/e2e/profiling.tar.gz
    lanes/bench/manifest.json
    lanes/bench/report.md
    lanes/bench/evidence.tar.gz
    lanes/report/manifest.json
    lanes/report/nightly-report.md
    reviews/<source-run>-<source-attempt>/<review-run>-<attempt>/manifest.json
```

每晚独立全量 Bench 使用 `sources/bench/runs/<archive-run-id>/attempts/<n>/lanes/bench/`；没有原生 run ID 时，由归档侧在执行开始前生成并持久化 UTC 时间 + UUID，保留原生 ID 为空且标明生成来源。定时执行、失败后上传和中断补传由真实 Bench 入口接入；Bench 不依赖 GitHub workflow。若另有 Nightly 实际调用 reusable workflow，使用调用者身份 `nightly`，显式传入并校验，而非猜测。每个 lane 独立写入自身前缀，单一 writer；report 是独立 lane，不覆盖原证据。仓库名等路径段校验为安全字符，拒绝 `..`、绝对路径及任意前缀，禁止凭 Issue 输入拼接越权地址。

Issue 使用 `obs://` 作为稳定逻辑地址，附对象清单与已授权下载命令/内部入口；私有桶地址本身不是公开下载链接。不能把长期签名 URL、AK/SK 或凭证放进 Issue。若访问者无权限，显示申请受控只读授权的入口；公有 Issue 只放脱敏摘要和可公开的引用，不假定外部贡献者可访问私有桶。

### 4.1 Manifest v1 与发布协议

每 lane 的 `manifest.json` 包含：schema `digitalmate.evidence-manifest/v1`；repo、workflow、run_id、attempt、lane、job URL、UTC 时间；测试结果及实际执行/跳过状态；source SHA、客户端版本、设备/系统及真实 backend 镜像 digest/来源（未知明确为 `unknown`）；case IDs；对象相对路径、用途、字节数、SHA-256、内容类型与脱敏级别；`archive_status`、缺失项及原因；复现描述对象引用。Bench 增加 profile、task/dataset/grader 版本或 hash、seed 或 `not-supported/unknown`、trial、模型/provider、baseline 和隔离条件。Manifest 本身不包含秘密及未经处理的用户数据。

写入顺序：受控目录打包并先检查脱敏 → 上传数据对象 → 对每个对象校验上传结果并读取/下载核对 SHA-256（不能把 ETag 一概视为 SHA-256）→ 最后发布 manifest。只存在文件而缺少有效 manifest 时视为未完成；不完整的上传以独立 `archive_status=partial/failed` 明确呈现，不宣称成功。下游严格校验 manifest 身份、对象大小和 hash。相同身份重试只能接受内容一致；冲突停止并报警，不覆盖已发布内容。具体条件写入/对象版本能力须实测，若不支持则使用唯一上传 ID 加不可变完成指针及权限约束，解决竞争和未知写入结果；不可假设 OBS 原生原子重命名。

### 4.2 镜像与复现包

Issue/manifest 必须记录 **实际运行**镜像 registry 地址和 digest、构建 SHA、平台/架构，以及 App 包版本/hash；tag 仅作辅助。标准位置 `lanes/<lane>/repro/` 下保存 `repro.json`、`README.md`、最小测试脚本/配置、依赖锁及校验和。脚本从固定源码 SHA 调用既有 owner 的入口，记录输入、命令、前置、隔离/重置、期望及实际结果；用环境变量注入凭证，不包含 token、私钥、真实数据或未经许可的数据集。无法发布时记录缺失和受控获取方式。

考虑 registry 镜像保留期：以实际运行的不可变 digest 为身份，导出 OCI archive 到 OBS 的镜像去重区 `digitalmate/v1/images/sha256/<digest>/image.oci.tar`，同时记录 archive 的 SHA-256、平台及来源；各 run 的 manifest 引用该对象，避免同一镜像重复上传。镜像对象和关联 Issue 的保留关系须由生命周期方案保护。受权限、容量、许可或技术条件阻塞而未能归档时，明确标记 `missing/blocked`、原因及 registry digest，不能称为完整复现包。registry 仍是部署来源，OBS 为归档副本；禁止只记录 `latest`。

## 5. Issue Form 与提单 Skill

新增专用 GitHub Issue Form（拟 `.github/ISSUE_TEMPLATE/007-test-failure.yml`）和仓库内提单规范 Markdown；Agent Skill 作为该规范的执行入口，复用现有用例 skill 与 owner 脚本，不复制测试逻辑。此处的 skill 是待实施交付物，遵守仓库技能和受保护文件检视规则。

| 字段 | 要求 |
| --- | --- |
| 来源和标题 | `[ST/E2E/Bench][case-id] 症状`；run/attempt、job URL、case/profile/task/trial；去重候选 |
| 期望 / 实际 | 可观察行为、失败断言、错误摘要、复现次数；区分产品缺陷、环境阻塞、未判定 |
| 版本和镜像 | 源码 SHA、客户端版本/hash、真实部署镜像 digest/构建 SHA、模型及设备/系统；未知要显式说明 |
| 环境与隔离 | runner/设备类型、服务配置标识、依赖、重置结果和共享资源占用；不写秘密 |
| 复现 | 原生 Bench / ST / E2E 入口、固定参数、输入和期望；证据包 `repro/README.md` 路径；状态 `verified / partial / blocked` 与真实执行记录 |
| 证据 | OBS manifest 地址、日志/截图/报告的相对路径及 hash；缺失说明；隐私安全处理 |
| Bench 附加 | 数据/task/grader hash、模型配置、seed 或不可用原因、trials、统计及 baseline、ST 候选与实际等价验证状态 |
| 分诊 | 影响范围、可能归属、已有 Issue、严重度建议；不能由 Agent 把猜测当根因 |

GitHub Issue Forms 对跨字段条件约束能力有限：form 提供明确字段，机器校验器/Skill 对不同类型检查必填；缺关键身份或证据时创建为待补充而非伪造。新表单及现有自动校验对截图的约束需联动，允许纯服务端问题用日志/结构化证据说明为何无截图；不得为通过检查上传无关图片。

Skill 流程：读取 run 结果和 manifest → 核验实际 SHA/digest、case 身份及对象完整性 → 检查敏感信息与访问权限 → 提取最小原生复现并按第 3 节评估 ST/E2E 候选 → 按模板生成草稿 → 搜索重复问题并提供关联 → 根据授权创建 Issue 或交人工确认；不自动运行会破坏共享状态的复现，不因上传失败重跑测试或重置设备。问题自动创建的触发条件、去重指纹及通知策略另行评审，不默认开启。

## 6. Nightly 上传、下载与失败语义

1. 选一个跨 Windows/macOS/Linux 可用、固定版本的 OBS 客户端/SDK，提供统一 `publish`、`fetch`、`verify` 接口及结构化退出码；先针对私有桶测试签名、TLS、大文件及 runner 网络。教程 Python 脚本可作为概念验证，需评估大文件分片、重试和校验，不能未经审计直接作为生产组件。
2. CI 通过专用最小权限身份访问固定前缀：写入端只能写本次前缀；report/看板/人工用只读身份；不直接让 GitHub runner 读取整个 K8s Secret。优先短期凭证；如暂不可用，使用仓库/environment secret 注入专用密钥，限制可信分支/工作流/runner，并制定轮换撤销。审查 fork/PR 执行信任边界和命令/日志泄露；不把 Secret 置于不可信代码上下文。
3. 各 lane 的 `always()` 归档步骤采集已有的脱敏结果、日志、performance/profiling，生成 manifest 并输出可定位路径与归档状态；作业提前取消或 runner 故障时允许无 manifest，report 识别为 unavailable。大文件限额、并发、超时和断点续传按实测定值。
4. report 等待 ST、live-wire、component、image、E2E、Bench 的终态，从对应同一 run/attempt 的 manifest 读取摘要，显示 job result、测试结论、归档状态三列；缺文件为 unknown/unavailable，汇总报告自身也入 OBS。保持现有测试 gate 语义：OBS 失败不把测试改成失败或成功；独立输出醒目的 archive failure，供独立检查/告警，是否成为发布门禁由评审决定。
5. 历史 `case-review` 对 OBS 源按 run/attempt 查找；旧版本缺 OBS 时回退 GitHub 原 artifact，继续做源码、run.json 和 source-manifest 哈希绑定。review 输出写独立路径，永不修改原证据。
6. 与实际看板维护方确认消费者后，按 manifest 同步读取 ST summary、E2E performance、Bench report；保持当前数据 schema 和来源可追溯。私有访问不能使公开静态站点暴露原始日志；仅发布审核过的聚合数据。切流期间两个来源有明确优先级和去重 key：repo/run/attempt/lane/object；不重复合并。

## 7. 权限、保留与故障恢复

- 日志、截图、录屏、transcript、复现输入可能含密钥或个人信息。发布前复用并补齐现有脱敏，采用允许列表收集；敏感检测未通过则隔离并报告，不上传原文、不输出命中内容。不能保证所有视觉敏感信息自动识别，必要时人工处理。
- 建议临时 Nightly 原始证据 30 天、轻量 summary 90 天、已关联 Issue 的复现包 180 天；这是待成本和 owner 确认的建议，不是当前桶配置。Issue 包应复制到独立受控保留前缀并记录来源和 hash，不能因 nightly 生命周期提前删除；关闭 Issue 与删除策略需明确。按固定前缀配置生命周期、成本监控和过期前提示；不得承诺永久保存。
- 网络超时或写结果未知：先按对象 key 和 hash 核对再安全重试；不覆盖不同内容。上传失败、下载无权限、对象缺失/hash 不符、归档过期均展示为独立故障，保留 runner 本地的安全恢复方式及有限保留时间；不能依赖配额已满的 Actions 作为唯一兜底。临时文件在完成或到期后清理。
- 记录访问与归档操作的审计信息；对象版本、加密、生命周期、成本及地域策略在实施前由桶 owner 核实并配置。

## 8. 交付阶段与验收

| 阶段 | 交付与验收 |
| --- | --- |
| 0 契约与资源 | Issue/manifest/schema、桶和 prefix、权限、脱敏及生命周期经 owner 评审；确认三个 runner 和看板的连接与角色；核对镜像保留与数据许可。 |
| 1 归档组件 | 测试上传/读取/校验、重试幂等、冲突、截断/hash 错、缺失、权限不足、失败状态、Windows/macOS/Linux 路径与大文件；凭证不得进入日志。 |
| 2 Nightly 试点 | 选择获授权的测试 run，ST、E2E、Bench、live-wire、component、performance、profiling、review、report 全链路按实际运行范围验证；从 OBS 恢复并检验与本地证据一致，失败/跳过不得伪装通过。测试结果与归档状态分别检查。 |
| 3 消费者迁移 | report 的完整依赖和所有 lane、历史 review 的 OBS/旧 artifact 读取、实际看板三个消费者分别验收；比较同 run 的摘要和历史去重，不泄露原始私有证据。 |
| 4 提单与复现 | 分别用一次 ST、E2E、Bench 已知失败生成草稿；从干净受控环境按清单执行原生复现，记录环境、真实参与者、观察、失败/阻塞；至少验证一个可转换 ST 候选及一个不可转换 Bench 样例，不改变既有 gate。 |
| 5 切换与运维 | 消费方完成切换且回退路径可用后停止 Nightly 的大体积 Actions 上传；连续验证、监控成本与过期，保留可查的迁移和回退记录。独立 eval 与其他 workflow 另列迁移。 |

测试必须记录提交 SHA、runner/设备、实际镜像 digest、网络和替代参与者；共享设备/部署先确认操作权。方案评审不等于真实云端上传、看板采集、真机测试或复现已通过。

## 9. 待决定事项

1. OBS 桶 owner、专用身份及哪些协作者/看板可读取；是否能提供短期凭证与 prefix 条件权限。
2. 全部涉及的镜像归档范围（后端、客户端构建及其他实际参与者）、目标镜像尺寸、去重与保留期、registry 生命周期及费用预算。
3. 公开仓 Issue 与私有证据的协作方式、日志/截图的允许采集范围、脱敏审核人。
4. OBS 归档失败是独立告警还是未来发布门禁；结果与归档保留分离。
5. 正式文档及 skill owner、Issue Form 字段/标签和自动提单授权；旧历史证据的迁移或按原路径到期。
6. 当前在线 dashboard 的真实工作流和所在仓、访问权限及迁移窗口；独立 eval 的基线与存储迁移排期。

按仓库 Feature 规范，实施前应建 Feature Issue、关联正式设计稿并在合并前完成评审；本草案不能替代要求的可编辑设计模板及必要的契约/权限变更评审。
