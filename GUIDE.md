**简体中文** · [English](GUIDE.en.md) · [日本語](GUIDE.ja.md) · [한국어](GUIDE.ko.md)

# 神牛 iT32 胶片 TTL · F1.20 使用指南

仅适用 **方头 iT32 原厂 V1.18、X5 N 和尼康 F80**。圆头 iT32R 不适用。本项目与神牛、尼康无隶属关系。请先阅读[已知问题](TESTING.md)。

## 选一版

| 灯体 | X5 N | USB 能看到什么 |
| --- | --- | --- |
| Photo 拍摄版 | BB18 | 最近 1 发、合体基准、分体上限、底座状态 |
| Engineering 工程版 | BB19 | 最近 8 发、分体计时、合体触点记录、读屏 |

拍摄功能相同。F1.18 补丁用户需要同步更新底座。F1.19 或测试版 F1.20 沿用同一分支时，底座文件相同，可以没有进度条。切换分支可能更新底座。刷回原厂灯体不能保证底座一起回退。

## 生成固件

从[发布页](https://github.com/TIMEKB/Godox-iT32-X5N-Nikon-F80-Film-TTL/releases/tag/F1.20)下载并解压 `Godox-iT32-X5N-Nikon-F80-Film-TTL-F1.20-source.zip`。从[神牛官网](https://www.godox.com/firmware-flash/)获取 **iT32 Firmware V1.18**，把原厂 ZIP 放在解压目录。在这个目录用 Python 3.12 运行以下命令。输入也可以是原厂 BIN。

```sh
python3 fttl.py build Godox_iT32_V1.18.zip --profile photo
python3 fttl.py check iT32_F1.20_Photo.bin --profile photo
```

工程版把两处 `photo` 改为 `engineering`，检查文件名改为 `iT32_F1.20_Engineering.bin`。生成器只用 Python 标准库，会核对原厂文件、底座和完整输出的 SHA-256，拒绝覆盖已有文件。校验失败请停止。

## 安装与确认

1. 确保电量充足。关机，整套灯离开相机，保持 X5 N 吸合。灯头避开人，朝空墙。按住 SET 接 USB 进入升级模式。
2. [原厂升级说明](https://www.godox.com/firmware-flash/)指定 [Godox G3](https://www.godox.com.cn/firmware-G3/) 1.1 或更新版。改版尚未验证 G3 实机安装。若工具拒绝文件，请停止。写入期间保持供电和连接。
3. 写完拔线，长按电源开机。若出现热靴升级进度，等主屏恢复。「设备信息」应显示 **F1.20**。升级文件内部保留原厂型号标签。
4. 首次开机静置观察，别按试闪。若有意外闪光、发热或异味，关机断线停用。安装 PyUSB 和 libusb 后，可接回 USB 做只读核验。工程版将 `Photo` 换为 `Engineering`。

```sh
python3 it32_clean_read.py --profile Photo --verify --fresh --seconds 180
```

新版读取器会拒绝补字前的同名测试版。进度条只能说明升级流程启动过，实际底座版本以回包为准。

## 拍摄

关机装稳热靴，再开机。灯体选 **Wi-Off**，下滑点模式格，沿 **TTL → M → Multi → FTTL** 切换。F80 建议 M 档、点测光、1/60 秒，ISO 按胶卷设置。[F80 同步上限为 1/125 秒](https://nij.nikon.com/cms/support/manual/slr/F80_Jp_07.pdf#page=89)。先用测试卷，空仓无法验证胶片曝光。

| 合体 | 分体 |
| --- | --- |
| ![相机提前停闪](assets/dock-camera.png) | ![分体保留合体基准](assets/rx-locked.png) |
| 在机身调闪光补偿。先拍一张作基准。 | X5 N 留在机顶，取下灯体进入 RX。拨轮每格约 1/3 档，调整发光上限。 |
| ![定时器关断示例](assets/dock-limit.png) | ![分体到达设定值](assets/rx-local.png) |

- **相机触发停止** 表示合体同步线提前释放，或分体收到有效无线 STOP。**达到设定功率** 表示分体先到较低的设定值。
- **已达最大闪光时长** 表示估算功率为 1/1，且门控时长用满当次上限。此提示优先显示。其余定时器关断记录显示 **灯内超时停止**。这些提示都不能确认曝光是否准确。
- 最新一次合体 FTTL 拍摄会更新基准，包括超时的那一发。分体不会覆盖它。无基准时仍可无线停闪，拨轮暂不可调，最晚可到满功率时长。
- 正常关机保存模式和合体基准。分体微调在关机或下一次合体 FTTL 拍摄时清零。恢复默认会清除基准。
- 看到「FTTL 已停用」先看左上角。按提示吸合 X5 N、检查底座版本或关闭高速同步。若显示「设置异常」，下拉选普通 TTL，确认底座后再选 FTTL。

<details>
<summary>合体拨轮的彩蛋</summary>

![木鱼功德计数](assets/dock-merit-total.png)

5 秒内转过 10 格，第 11 格开始计数。停转 5 秒、触屏、按键、快门同步或检测到新测光信号都会退出。计数不调功率，关机清零。

</details>

## 闪光原理

TTL 表示通过镜头测光。不同系统的测光时机和热靴信号有所不同。

![胶片 TTL 与数码 i-TTL 的测光时刻](assets/ttl-timing.png)

**F80 标准胶片 TTL，边闪边测。** 快门打开，机身通过 X 触点触发主闪。反射光经镜头落到胶片上，机身累计胶片面反射的光量，够了就通过热靴发 STOP。合体时，X5 N 随即释放同步线，iT32 据此停闪。灯体无需先取得焦距、光圈或 ISO。[尼康胶片面测光示例](https://nij.nikon.com/products/lineup/slr/fm3a/features.html) · [F80 热靴规格](https://nij.nikon.com/products/lineup/slr/f80df80s/spec.html)

**尼康数码 i-TTL，先测再闪。** 机身先测预闪反射光，计算主闪所需光量。F80 搭配兼容闪光灯和镜头做 3D 均衡补光时也会预闪，仅凭预闪无法判断控制方式。[尼康 i-TTL 说明](https://onlinemanual.nikonimglib.com/z50/zh-cn/09_menu_guide_03_21.html) · [F80 手册第 80、88–89 页](https://nij.nikon.com/cms/support/manual/slr/F80_Jp_07.pdf#page=80)

**从 f/4 收到 f/8 会怎样？** 其他条件不变，以闪光为主时通常需要约 4 倍闪光量。F80 可以更晚发 STOP，闪光时长与光量并不成正比。无线转发有延迟，分体用合体基准限制输出，也可能在 STOP 到达前就停闪。沿用 f/4 的基准拍 f/8 可能欠曝。换光圈、距离或灯位后，建议合体重拍一张。

[回到首页](README.md) · [验证与限制](TESTING.md)
