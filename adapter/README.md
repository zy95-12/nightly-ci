# adapter — DigitalMate 在 nullius 上的接入层

DigitalMate 参加 nullius 基准评测时，需要一小块胶水代码把评测侧和产品侧接起来。这个目录就是那块胶水，**不是**产品代码，也**不是** nullius 本体。

父目录的流水线通过 `nightly.py:prepare_catalogue()` 把它装进 `/root/dmcat-*/agents/digitalmate/`，
再由 `contracts.py` 在跑前确认它和产品接口还对得上。

## 为什么需要它

nullius 跑一个 agent 时，通过 Hive 协议向产品送 prompt、轮询结果。早期这块由 `hive_gateway.py` 承担——它自带一份 WebSocket 客户端，等于把产品的线上协议又描述了一遍。后果是产品侧改了协议，评测侧不会知道，要有人手动抄过来。

DigitalMate 后来把客户端收到产品里（`server/hive_client`），于是接入层只剩两件事该由评测侧负责：

1. **协议名映射** —— `agent.json` 里的 `hive.protocol` 对应产品客户端的哪个 dialect
2. **把问题当答案** —— Bee 需要用户输入时产品侧会 `raise WAITING_USER`（产品侧的刻意设计，不是失败），而评测侧有"用户"可以回答，所以这里接手，按产品同样的礼节收尾

其余全部走产品自己的代码。这条边界很重要：适配层不许发明协议词汇。

## 文件

| 文件 | 作用 |
|---|---|
| `catalogue.py` | 接入层本体。`binding()` 解出 dialect，`submit()` 完成一次提问到取答案的往返 |
| `test_digitalmate_catalogue.py` | 10 条用例，跑在**产品真实的** `server.hive_client` 上，对端是产品自己的脚本化 fixture |

`catalogue.py` 原样取自 [zy95-12/nullius](https://github.com/zy95-12/nullius) 的 `feat/digitalmate-hive-adapters` 分支
`app/nullius/catalogue/agents/digitalmate/catalogue.py`，提交 `cbfac3c`。

## 怎么跑

需要一个准备好了的 DigitalMate 安装，也就是源码里有 `server/hive_client/`。用 `DIGITALMATE_SOURCE` 指向它的**导入根**（包含 `server` 的那层目录，不是 `server/` 本身）：

```bash
DIGITALMATE_SOURCE=/path/to/digitalmate/src python -m unittest test_digitalmate_catalogue -v
```

```
Ran 10 tests in 0.185s
OK
```

不设 `DIGITALMATE_SOURCE` 会 skip 掉 8 条需要真实客户端的用例，剩下 2 条校验协议名解析和报错文案：

```
Ran 10 tests in 0.046s
OK (skipped=8)
```

依赖只有 `websockets`（产品侧用 15.0.1）。测试本身不碰真实 socket，`transport.connect` 被 patch 掉，所以不会连到任何端口。

## 已知的平台限制

这批用例在 Windows 上全绿。nullius 仓里另有一批和本接入层无关的用例（`test_digitalmate_run` / `test_digitalmate_acp`）在 Windows 上有 6 条失败——`chmod 600`、POSIX 进程组、`/workspace` 路径这几类平台差异。改动前后结果一致，不是这次引入的。
