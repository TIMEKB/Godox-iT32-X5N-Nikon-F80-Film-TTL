# F1.18 验证与边界

**预发布。** 本版有离线回放和可复现构建，尚未刷到实灯。原厂 [iT32 手册](https://www.godox.com.cn/Downloads/Godox_iT32.pdf) 与 [F80 规格](https://nij.nikon.com/products/lineup/slr/f80df80s/spec.html)分别说明了原有模式与热靴触点。下表的改动来自本项目固件。

| 项目 | 原厂 V1.18 | F1.18 |
| --- | --- | --- |
| 模式 | TTL、M、Multi | 保留，新增 FTTL。旧实验版 FTTLA 已移除 |
| 合体 | 原厂 TTL 补偿和距离栏 | F80 同步起闪，X5 N 根据停闪信号释放同步线。灯体备用定时器设为 1,000 µs |
| 分体 | 原厂无线控制 | 同序号无线 STOP 和本地上限先到先停。零档按合体门控时长和回电读数换算，最多设为 950 µs |
| 同步 | 支持高速同步 | FTTL 仅普通同步。切回其他模式后请复核 H 设置 |
| 待机 | 原厂待机策略 | 配对的 FTTL 保持接收，可能更耗电。测光信号可唤屏，无法保证每次半按都产生新信号 |
| 模拟闪光 | 原有尼康模拟连闪入口 | 为避免意外连闪，关闭该入口。此项也影响普通模式，Multi 独立保留 |

合体监测 PA6 的低电平与下降沿锁存。FTTL 不依赖相机发送光圈、ISO 或焦距。无线传输会有延迟，功率上限也无法撤回已发出的光。改变距离、光圈、反射面或灯位后，应重新取基准。**门控时间相近不代表光量相同。**

| 无线 STOP 先到 | 分体到达保护限时 |
| :--- | :--- |
| ![收到无线停闪](assets/rx-radio-stop.png) | ![分体超时](assets/rx-limit.png) |

## 本次审查

- 设备信息区分 V1.18 与 F1.18。USB 标记为 `F118`，灯体配对需核对 BB16 或 BB17 的新回包。
- 恢复默认后清除旧基准和分体目标，门控历史独立保留。工程版在读数期间换档或拆装时会重读，避免把两次状态拼在一起。
- 写入后的 `--verify --fresh` 检查首帧已有的门控记录、回电和拦截状态。读屏需在状态稳定时取得两幅相同的完整画面。
- 工程版热靴记录可能属于较早的合体拍摄。分体时 USB 接在灯体，不能据此还原远端底座的逐发 PA6 波形。2 秒是触点观察窗口。

## 证据与缺口

- [离线报告](OFFLINE.json)覆盖灯体与底座 ARM 指令回放、原厂界面对比、设置迁移、损坏记录、异常无线包、STOP 边界和模拟时钟。界面图由固件渲染，示例数据来自模拟输入。
- 历史实机记录中，v4 工程版发生过一次用户确认的主动拍摄，X 同步后约 172 µs 观察到 PA6，灯体门控约 104.9 µs。两者计时起点不同。早期 BB14 RC1 搭配 BB12 曾静置频闪，根因未确定。
- 正式发布前仍需在两分支分别确认实机安装、底座回包、冷启动和静置无误闪、纯电池熄屏首发、装片合体与分体对照。用测光设备或成片比较曝光，另测续航。尚未证实双端回退。

## 从源码复核

使用 Python 3.12 与 LLVM 20.1.8，设置 `LLVM_BIN` 指向该版本的 bin 目录。将原厂 ZIP 放在项目根目录。输出目录应为空。此过程不会访问 USB。

```sh
python3 -m pip install -r requirements.txt
mkdir verified
python3 -B src/godox_it32_clean_test.py --factory Godox_iT32_V1.18.zip --output verified
python3 fttl.py check verified/iT32_F1.18_Photo.bin --profile photo
python3 fttl.py check verified/iT32_F1.18_Engineering.bin --profile engineering
```

历史固件迁移回放另用本地旧样本执行。仓库只附差分、源码和报告，不附原厂固件、成品 BIN 或刷写器。补充字形的许可见 [FONT-LICENSE.txt](FONT-LICENSE.txt)。

[回到首页](README.md) · [生成与安装](GUIDE.md)
