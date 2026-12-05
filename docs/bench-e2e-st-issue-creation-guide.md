# DigitalMate Bench / E2E / ST 问题提单教程

状态：提单操作草案，供人工及 Agent 使用；2026-11-24。适用于一次评测发现的问题。每晚独立全量 Bench 与 Nightly 都需要上传 OBS。Bench 不一定有原生 run ID，可由归档侧生成并持久化归档 ID；具体触发器、产物和复现命令由 Bench Agent 根据现场情况补充。本教程不假定 Bench 使用 GitHub Workflow，也不假定它支持 ST 复现。

## 一、什么时候创建 Issue

当一次 Bench、E2E 或 ST 执行发现可描述的异常，先保存证据，再判断：

- 产品行为、接口结果或稳定性出现异常：按仓库 **Bug report** 表单创建 Issue。
- 设备离线、模型服务不可用、数据未下载、权限不足等导致用例无法执行：记录为环境或测试基础设施问题，不把 `blocked`、`skipped`、`unknown` 写成产品失败。
- 同一现象已有 Issue：补充本次版本、执行记录和证据链接；不同根因尚未确定时说明关联，不凭猜测断定重复或根因。
- 不需要等到复现成功才能报告，但必须如实标出 `已验证复现`、`尚未验证` 或 `无法复现/受阻`，以及已缺失的信息。

提单前搜索仓库中相同 case、报错和现象；确认这次实际运行的版本、参与者和证据。不要为了复现擅自重置共享环境、删除数据或占用设备，先确认资源使用权。

## 二、收集提单材料

| 类别 | 收集什么 | 如何填写 |
| --- | --- | --- |
| 问题 | case ID、实际现象、期望结果、错误、发现时间、频次 | 写具体输入和可观察结果；不要仅写“失败了” |
| 运行身份 | 测试类型、执行入口、run ID / attempt、执行记录链接 | 填写真实来源和原生 ID；没有原生 ID 时填写生成并持久化的归档 ID，同时明确原生 ID 为 `无` |
| 代码和版本 | 源码 commit SHA、App 版本及包 hash、实际后端镜像 registry 地址和 digest | 多组件分别记录；镜像 tag 不替代 digest；未知写 `未记录` |
| 环境 | 真实设备或模拟器、系统/架构、runner、后端、模型及关键配置 | 指出真实参与者与 fixture、mock 或 replay；不要泄露账号及凭证 |
| 复现 | 环境准备、固定输入、执行命令/脚本、期望和实际结果、复现次数 | 使用真实入口；先记录结果再判断是否复现；缺参数、脚本或资源就写受阻原因 |
| 证据 | 原始日志、测试报告、截图/录屏、脚本、镜像和其 SHA-256、可访问位置 | 先脱敏；在 Issue 写摘要及受控地址，证据不可获取时明确写缺失 |
| Bench 附加 | 实际执行方式、任务/数据版本、输入、结果、grader、模型、trial 数、seed、baseline、状态隔离 | 由 Bench Agent 按实际产物填写；不支持或未记录的字段须说明 |

镜像、日志、脚本计划统一归档在私有 OBS 桶 `digitalmate-ci-log`（香港，`ap-southeast-1`）。**当前统一上传器、路径和 manifest 尚在设计中，不能默认它们已经存在。** 已经实际上传时填写真实 `obs://` 对象地址、相对文件名和 SHA-256；尚未上传则填写 `待归档`，不要编造地址或声称能下载。有关访问方法参考本机 `OBS-访问教程.md`；上传前按既有授权和工具能力确认桶、前缀、完整性和读取权限。

镜像、日志、复现脚本的目录格式、manifest、手工上传和下载校验步骤见 [OBS 证据存储格式与操作教程](obs-evidence-storage-guide.md)。

Issue 面向的人员未必有私有桶权限。正文只写可公开的脱敏摘要和逻辑地址，私有证据通过受控授权提供；不在 Issue、脚本、日志或公开截图中放 AK/SK、token、用户数据或长期签名链接。复现脚本使用运行时注入的凭证，并说明需要哪些权限，不包含凭证本身。

## 三、填写现有 GitHub Issue Form

当前仓库使用 `.github/ISSUE_TEMPLATE/001-bug-report.yml`，且禁止空白 Issue。打开 [DigitalMate 新建 Issue](https://github.com/openJiuwen-ai/DigitalMate/issues/new/choose)，选择 **Bug report**，按下表填写。表单、规则和校验器均可能变化，实际提交时以目标仓默认分支为准。

| 表单字段 | 填写内容 |
| --- | --- |
| Title | `[Bug]: [ST/E2E/Bench][case ID] 一句话描述现象`；通过表单填写时避免重复 `[Bug]:` 前缀 |
| Checklist | 实际搜索相关问题、核对版本和材料后勾选；有不确定项先查清，不虚假勾选 |
| 🐞 Detailed Description of the Problem | 测试来源、期望与实际、最小复现步骤、命令和失败信息，以及复现状态 |
| Detailed Environment Information Description | 执行环境、设备、后端、模型、参与者及隔离/重置条件 |
| Version Information | 源码 SHA、实际运行镜像 digest、App 和相关组件版本；未知项说明 |
| Additional Information | run 链接、OBS 证据清单、hash、关联 Issue 和 Bench 附加信息 |
| Screenshots / Recordings | 提供可公开、已脱敏且与问题相关的真实截图或录屏 |

当前 Bug Form 和 `docs/protocols/contributing.md` 要求截图或录屏，包括没有 UI 的问题。若缺少合适的真实视觉证据，先如实注明并补充，**不要伪造或上传无关截图**；Issue 可能被标为 `needs-template`。以后如需允许纯服务端问题使用结构化日志替代截图，需要另行修改并评审表单、协议及校验器；目前尚未生效。

### 通过 API 或脚本提单

API 不会自动套用 Issue Form 默认值。按仓库规则，调用方必须显式设置标题前缀 `[Bug]:`、`bug` 标签，并在正文使用表单中精确的 `###` 标题和非空内容。自动化须在创建前自行验证：仓库的创建后检查不一定会对 `GITHUB_TOKEN` 创建的事件或 bot 运行。创建 Issue 是外部写操作，按实际任务授权执行；先生成并检查草稿，确认不含敏感信息。

## 四、可复制的 Issue 正文草稿

以下标题与现有 Bug Form 对齐。方括号只是占位符，提交前替换为真实信息；缺失项写清状态及原因，不要将示例当成运行结果。API 提交时同时设置标题和 `bug` 标签。

```markdown
### Checklist
- [x] I have searched for related issues but did not get the expected help.
- [x] This bug has not been fixed in the latest version.
- [x] Please note that if your bug description lacks corresponding environment information and a minimal reproducible demo, it will be difficult for us to reproduce and resolve the issue, which will reduce the possibility of receiving feedback, or even lead to the issue being closed.

### 🐞 Detailed Description of the Problem
- 来源：[ST / E2E / Bench；实际执行入口]
- Case / task / trial：[填写实际身份]
- 现象：[输入、触发条件及实际观察]
- 期望：[可验证的预期结果]
- 实际：[实际结果和失败断言或报错摘要]
- 复现状态：[已验证复现 / 尚未验证 / 无法复现或受阻；写明原因]
- 发生次数：[例如 2/3；未测试则写未测试]

复现步骤：
1. [准备环境及输入，说明共享环境使用权]
2. [运行实际命令或脚本；引用 OBS 中的相对路径，不填凭证]
3. [观察点和期望结果]
4. [实际观察及运行记录；未执行则明确写出]

### Detailed Environment Information Description
- 设备 / 模拟器 / runner：[型号、OS、架构、实际参与者]
- 服务端及依赖：[环境标识、接口、实际参与者，敏感内容脱敏]
- 模型 / provider / 参数：[实际值或未记录]
- 初始状态与隔离：[实际重置方式、结果或未知]
- fixture / mock / replay：[有无及其覆盖范围]

### Version Information
- 源码 commit：[完整 SHA 或未记录]
- 实际服务端镜像：[registry 路径及 sha256 digest，或未记录]
- App 包：[版本、构建来源及 hash，或不适用 / 未记录]
- 其他参与组件：[版本或未记录]

### Additional Information
- 执行记录：[实际 run ID、attempt、链接，或未记录]
- OBS 证据：[实际 manifest / 日志 / 复现脚本 / 镜像地址和 SHA-256；未上传写待归档]
- 关联问题：[链接或未发现]
- Bench 信息（适用时）：[任务、数据、grader、模型、trial、seed、baseline、隔离及其版本或未记录]
- 缺失项及原因：[明确列出]

### Screenshots / Recordings
[此处放真实、相关、已脱敏的 Markdown 图片链接或 GitHub 录屏附件；缺失时如实注明并补充]
```

## 五、提单后如何让别人复现

1. 确认接收人可以读取 Issue 引用的私有证据，且证据、镜像和脚本确实存在；对文件核对 SHA-256，镜像核对实际 digest。
2. 在隔离且获得授权的环境中，按指定源码、镜像、设备和配置运行原测试入口；保留命令、运行身份、日志、断言结果及真实参与者。
3. 将结果写回 Issue：已复现、未复现或受阻；写次数、环境差异及证据。模型/外部依赖存在随机性时，不把一次未复现等同于问题消失。
4. 如果只运行了 mock 或 replay，明确其范围，不能称为真实服务或设备复现。

## 六、交给 Bench Agent 补充

请 Bench Agent 从当前实际运行方式和真实产物出发，更新本教程及相关方案：

1. 确认每晚全量 Bench 的真实定时入口、执行环境、任务选择、配置来源和产物目录；无原生 run ID 时采用 OBS 教程中的归档 ID，并明确其来源；给出可复制的最小单任务复现方式与前提。不要假设使用 Nightly。
2. 给出失败 task、trial、输入、日志、模型、grader、数据集版本、seed、baseline、指标及 hash 的实际提取方法；对不存在或不可固定的项目写明限制。
3. 核实实际使用的源码版本、镜像及其 digest 的获取方法，明确需要归档到 OBS 的对象、大小和数据集许可；提出兼容真实运行身份的固定路径。OBS 路径在实施前都是提案。
4. 按实际 Bench 比较方式说明如何固定条件、重复次数与判断性能回退，区分产品失败、评分故障、环境阻塞和统计不确定性。
5. 评估是否能把具体失败转成 ST：仅当输入、状态、参与者和断言能表达原问题时输出候选；通过对应真实入口验证之前，保持 `候选 / 未验证`。原生 Bench 复现和证据继续保留。
6. 补充每晚全量 Bench 的 OBS 上传、失败告警和原 ID 补传机制；使用一次真实失败验证提单草稿及复现流程，记录成功、失败和未运行项；如需执行共享资源或访问敏感数据，先确认资源归属和授权。

关联总体方案：[Bench / E2E / ST 提单与 Nightly OBS 归档设计](bench-e2e-st-issue-obs-design.md)。该方案中与 Bench 实际执行、来源和路径有关的内容以 Bench Agent 后续核对为准。
