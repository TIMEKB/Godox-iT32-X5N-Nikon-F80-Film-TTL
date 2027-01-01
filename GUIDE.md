**简体中文** · [English](GUIDE.en.md) · [日本語](GUIDE.ja.md) · [한국어](GUIDE.ko.md)

# 神牛 iT32 / iT32R 胶片 TTL · F1.0 使用指南

适用 **方头 iT32 原厂 V1.18** 或 **圆头 iT32R 原厂 V1.02**，搭配 X5 N 和尼康 F80。两款灯都显示 F1.0，固件不能混用。本项目为非官方预发布，F1.0 仅做了仿真验证。请先阅读[已知问题](TESTING.md)。

## 选一版

| 版本 | X5 N | USB 能看到什么 |
| --- | --- | --- |
| Photo 拍摄版 | BB18 | 最近 1 发、合体基准、分体上限、底座状态 |
| Engineering 工程版 | BB19 | 最近 8 发、分体计时、合体触点记录、读屏 |

同一型号两版的拍摄操作相同。切换版本可能更新 X5 N。刷回原厂灯体后需另查底座版本。

## 生成固件

解压 [F1.0 源码和差分](https://github.com/TIMEKB/Godox-iT32-X5N-Nikon-F80-Film-TTL/releases/tag/F1.0)。从[神牛官网](https://www.godox.com/firmware-flash/)另行下载对应型号的原厂 ZIP 或 BIN，放在项目根目录。以下示例用 Python 3.12，按自己的灯体选一组即可。`build` 读取原厂文件，`check` 核验生成的 BIN。两条命令都能自动识别型号，也可用 `--model it32` 或 `--model it32r` 指定。

**方头 iT32 · Photo**

```sh
python3 fttl.py build Godox_iT32_V1.18.zip --profile photo
python3 fttl.py check iT32_F1.0_Photo.bin --profile photo
```

**圆头 iT32R · Engineering**

```sh
python3 fttl.py build Godox_Firmware_iT32R_V1.02.zip --model it32r --profile engineering
python3 fttl.py check iT32R_F1.0_Engineering.bin --model it32r --profile engineering
```

要换版本，请同时修改两条命令的 `--profile` 和待查文件名。另两个文件名是 `iT32_F1.0_Engineering.bin` 和 `iT32R_F1.0_Photo.bin`。生成器只用 Python 标准库，检查原厂文件、内置 X5 N 镜像和成品的 SHA-256。校验失败请停止。发布包不含原厂固件和刷写器。

## 安装与确认

1. 确保电量充足。关机，整套灯离开相机，保持 X5 N 吸合。灯头避开人，朝空墙。按住 SET 接 USB 进入升级模式。
2. 按[对应型号的原厂升级说明](https://www.godox.com/firmware-flash/)选择 [Godox G3](https://www.godox.com.cn/firmware-G3/) 版本，核对生成文件的型号。改版尚未验证 G3 实机安装。若工具拒绝文件，请停止。写入期间保持供电和连接。
3. 写完拔线，长按电源开机。若出现热靴升级进度，等主屏恢复。「设备信息」应显示 **F1.0**。升级文件内部保留原厂型号标签。
4. 首次开机静置观察，别按试闪。若有意外闪光、发热或异味，关机断线停用。安装 PyUSB 和 libusb 后，可接回 USB 做只读核验。

以下两行分别对应方头 Photo 和圆头 Engineering。选对应型号的一行，将 `--profile` 设为已安装的版本。圆头必须带 `--it32r`。

```sh
python3 it32_clean_read.py --profile Photo --verify --fresh --seconds 180
python3 it32_clean_read.py --it32r --profile Engineering --verify --fresh --seconds 180
```

底座版本以实际回包为准。进度条仅说明升级流程启动过。

## 用 SET 控制造型灯

| iT32R 合体主页 | LED 造型灯 |
| --- | --- |
| ![胶片像素界面](assets/round-dock.png) | ![造型灯和闪灭开关](assets/round-led.png) |

两款灯体的合体和 RX 主页都支持以下操作。示意图取自圆头固件离线回放。

1. 在 **FTTL 主页**短按 SET，造型灯按上次亮度点亮，滚轮直接调 1–10 档。低电时可以进页，快捷键不会强行开灯。
2. 轻触上方整块按钮切换「造型灯」或「闪灭」。橙色表示打开。下方亮度条也可触控。
3. 在 **造型灯页** 再短按 SET，关灯并返回原主页。触摸亮度条后仍可一次关灯退出。

**半按和拍摄可返回主页，同时保留造型灯开关与亮度。** 半按须由 X5 N 传来新的测光活动。持续测光时重复半按未必有新信号。拍摄返回依赖新完成的闪光记录，单独释放快门未必退页。原厂「闪灭」独立控制闪光时的造型灯行为。退页后若灯还亮着，再按 SET 进入造型灯页即可调光。

半按和实拍后自动返回仍待真机确认。下方拍摄示例使用方头画面。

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

**F80 标准胶片 TTL，边闪边测。** 快门打开，机身通过 X 触点触发主闪。反射光经镜头落到胶片上，机身累计胶片面反射的光量，够了就通过热靴发 STOP。合体时，X5 N 随即释放同步线，灯体据此停闪。灯体无需先取得焦距、光圈或 ISO。[尼康胶片面测光示例](https://nij.nikon.com/products/lineup/slr/fm3a/features.html) · [F80 热靴规格](https://nij.nikon.com/products/lineup/slr/f80df80s/spec.html)

**尼康数码 i-TTL，先测再闪。** 机身先测预闪反射光，计算主闪所需光量。F80 搭配兼容闪光灯和镜头做 3D 均衡补光时也会预闪，仅凭预闪无法判断控制方式。[尼康 i-TTL 说明](https://onlinemanual.nikonimglib.com/z50/zh-cn/09_menu_guide_03_21.html) · [F80 手册第 80、88–89 页](https://nij.nikon.com/cms/support/manual/slr/F80_Jp_07.pdf#page=80)

**从 f/4 收到 f/8 会怎样？** 其他条件不变，以闪光为主时通常需要约 4 倍闪光量。F80 可以更晚发 STOP，闪光时长与光量并不成正比。无线转发有延迟，分体用合体基准限制输出，也可能在 STOP 到达前就停闪。沿用 f/4 的基准拍 f/8 可能欠曝。换光圈、距离或灯位后，建议合体重拍一张。

[回到首页](README.md) · [验证与限制](TESTING.md)
