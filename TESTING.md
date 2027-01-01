**简体中文** · [English](TESTING.en.md) · [日本語](TESTING.ja.md) · [한국어](TESTING.ko.md)

# iT32 / iT32R 胶片 TTL · F1.0 验证与边界

**预发布。** F1.0 统一了两款灯体的显示版本，接替 F1.20。方头 iT32 基于原厂 V1.18，圆头 iT32R 基于原厂 V1.02。两款灯体的 Photo 和 Engineering 均只做了仿真验证。下方画面取自方头离线回放，示例读数不能用于判断实际曝光。

## 和原厂相比

| 项目 | 原厂 V1.18 / V1.02 | F1.0 |
| --- | --- | --- |
| 模式 | TTL、M、Multi | 保留这三种模式，增加 FTTL |
| 合体 | 灯上调补偿，显示距离范围 | X5 N 转发 F80 停闪信号，主屏显示估算功率、门控时长和停闪原因 |
| 分体 | 原厂无线控制 | 同序号无线 STOP 和本地上限先到先停，拨轮调上限 |
| 同步与待机 | 原厂逻辑 | FTTL 仅普通同步。保持接收会增加耗电。切回普通模式请复核 H 设置 |
| 模拟闪光 | 尼康模拟连闪入口 | 该入口在普通模式中也关闭。Multi 仍可用 |

### 1/1 和最大时长

以方头为例，限时依据原厂 M 档 1/1 表和起闪前的电容采样计算，通常为 **3,500 µs**，最高 **4,272 µs**。实际门控含程序开销，可能略长。光学持续时间需要单独测量。

| 估算 1/1，提前停闪 | 估算 1/1，用满时长 |
| --- | --- |
| ![上限前 0.1 微秒](assets/dock-near-maximum.png) | ![已达最大闪光时长](assets/dock-maximum.png) |
| ![分体收到无线停闪](assets/rx-radio-stop.png) | ![分体用满上限](assets/rx-limit.png) |

上排展示合体 1/1 的边界。下排展示分体提前停止和用满上限。用满时长优先显示「已达最大闪光时长」，USB 原始记录仍区分关断原因。无线延迟和灯位变化都会影响曝光。

### USB 标识 · F1.0

| USB | Photo · BB18 | Engineering · BB19 |
| --- | --- | --- |
| iT32 · F100 | `4631303005180000` | `4631303005190100` |
| iT32R · R100 | `5231303001180000` | `5231303001190100` |

同一型号的两版都支持造型灯快捷操作。工程版附加 USB 读屏。

## 已验证和未验证

- **F1.0 离线报告**　[方头 iT32](OFFLINE.json) · [圆头 iT32R](OFFLINE-iT32R.json)。按型号核对生成文件与回放结果，USB 标识用来区分灯体和版本。X5 N 版本需另查实际回包。
- **旧版圆头实机**　iT32R F1.20 Film LED2 Engineering 搭配 X5 N BB19，已确认从 FTTL 短按 SET 进入造型灯页、拨轮调亮度、再短按 SET 关灯返回。该次观察期间闪光计数为 0。
- **F1.0 待测**　两款灯体都需实测半按和拍摄后的退页与保灯。半按依赖 X5 N 新的测光信号，重复半按可能没有新事件。拍摄依赖已完成的闪光记录。原厂「闪灭」独立生效。还需验证 G3 安装、纯电池熄屏首发、合体及分体胶片曝光、续航和灯体与底座回退。
- **旧版方头记录**　F80 开机静置、未按快门时，底座曾请求亮屏。该次没有新增 X 同步或闪光记录。未保存触发时的原始波形，原因未定。更早的 BB14 RC1 搭配 BB12 曾意外频闪。

## 从源码复核

使用 Python 3.12 和 LLVM 20.1.8，将 `LLVM_BIN` 设为该版本的 bin 目录。把两份原厂 ZIP 放在项目根目录。两组测试分别写入已存在的空目录 `square` 和 `round`，回放不访问 USB。

```sh
python3 -m pip install -r requirements.txt
python3 src/godox_fttl_package_test.py --it32 Godox_iT32_V1.18.zip --it32r Godox_Firmware_iT32R_V1.02.zip
mkdir square round
python3 src/godox_it32_clean_test.py --factory Godox_iT32_V1.18.zip --output square
python3 src/godox_it32r_fttl_test.py --stock Godox_Firmware_iT32R_V1.02.zip --output round
python3 fttl.py check square/iT32_F1.0_Photo.bin --profile photo
python3 fttl.py check square/iT32_F1.0_Engineering.bin --profile engineering
python3 fttl.py check round/iT32R_F1.0_Photo.bin --profile photo
python3 fttl.py check round/iT32R_F1.0_Engineering.bin --profile engineering
```

仓库只含源码、差分、文档与报告。原厂文件、生成的 BIN 和刷写器不随仓库提供。[字形许可](FONT-LICENSE.txt) · [首页](README.md) · [使用指南](GUIDE.md)
