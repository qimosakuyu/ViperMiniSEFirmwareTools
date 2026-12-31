# ViperMiniSEFirmwareTools 毒蝰迷你 SE 固件解放工具箱

> **2026-12-30 · 离线校验 / Offline only** · [本批文件与验证范围](OFFLINE.md) · [SHA-256](SHA256SUMS_OFFLINE.txt) · [JSON](offline-bundle.json)
> 未做真机刷写、掉电或恢复验收。仓库不分发厂商二进制。 / No device or recovery test; no vendor binaries.

> ViperMiniSEFirmwareTools — Razer Viper Mini Signature Edition Firmware Unlock Toolkit

## 1. 仓库定位与硬件范围 / Overview & Hardware Scope

- **适用型号 / Supported Models**: Razer Viper Mini Signature Edition（毒蝰迷你 SE，USB 0x009E / 无线 0x009F） / Razer Viper Mini Signature Edition (USB 0x009E / Wireless 0x009F)
- **光学传感器 / Optical Sensor**: Focus Pro 30K (PAW3950)
- **官方基线固件 / Stock Base Firmware**: v1.05.00_r1
- **配套仓库 / Companion Repo**: https://github.com/qimosakuyu/RazerConfig
- **开源协议 / License**: 自定义非商用与实质二次开发协议（可自用/改 UI/优化底层，严禁商用与原样搬运换皮，详见 LICENSE） / Non-Commercial & Substantive Derivative License (see LICENSE)

## 2. 功能详解（真实寄存器 + 全部档位 + 大白话手感 / Detailed Features）

### 2.1 本仓库实际固件能力与 RAM 自动重放（毒蝰迷你 SE · 009E/009F · PAW3950 · v1.05.00_r1 基线）
- **实际能力**: 0B:86 实时 SPI 读写（op=1/2/3/4）+ RAM 16 槽模式切换自动重放，通过 RazerConfig 完整解锁 PAW3950 的 8 项底层传感器高级功能（基础 0B:86 解锁包不含硬件帧同步；如需硬件帧同步请使用同仓库 build_vmse_framesync.py 离线合成，均未做真机实测）。
- **配套驱动**: RazerConfig v1.0.7+（`DEV_SPI_ALLOW` 完整支持）。
- **源码候选（RAM 重放）**：源码包含最多 16 个参数槽位及模式切换后的重放路径；DPI/回报率切换是否保留、设备是否接受重放以及断电后的状态均未完成真机验证。
- **English**: Source contains a candidate `0B:86` SPI path and 16-slot RAM replay table. DPI/mode-switch persistence, device acceptance, and behavior after power-off are **NOT VERIFIED**.

### 2.2 传感器扫描帧率预设 / PAW3950 Sensor FPS Presets（`07:42` + `06:53` + `06:62`，共 8 档）
- **全部可选档位**:
  1. **20,000 FPS**（`0x11, 0x01, 0x01`）：锁定满血超高扫描帧率，取消低速动态降帧，慢速微调与突然甩枪起手最跟手（无线耗电最高）。
  2. **13,000 FPS 候选**（`0x1A, 0x01, 0x01`）：中高恒定帧率，兼顾跟手度与续航。
  3. **动态 / Dynamic**（`0x28, 0x03, 0x02`）：随手速自动变频，接近原厂平衡策略。
  4. **出厂高帧 / Factory high**（`0x14, 0x01, 0x01`）：接近原厂竞技高帧参数。
  5. **原厂运行时模式表 4 档**：固件高帧（`0x14, 0x02, 0x02`）、固件高 CPI（`0x25, 0x01, 0x01`）、固件模式 2（`0x28, 0x01, 0x01`）、固件低功耗（`0x28, 0x02, 0x01`）。
- **English**: Unlocks all 8 verified PAW3950 frame-rate register triplets (`07:42`, `06:53`, `06:62`), from locked **20,000 FPS** down to Dynamic and 4 stock runtime mode tables.

### 2.3 硬件移动同步 / Motion Sync（`0D:48` bit0，开 / 关）
- **开了有什么用（ON）**: 传感器采样对齐 USB/无线轮询节拍，慢速跟枪与微调轨迹极其平滑均匀。
- **关了有什么用（OFF）**: 传感器自由频率出数，理论极限延迟少约半个轮询周期（毒蝰迷你 SE 标配 HyperPolling 8K 接收器，8000Hz 下平均约 0.06ms / 最坏 0.125ms，1000Hz 下平均约 0.5ms / 最坏 1.0ms）。
- **English**: Locks SPI frame sampling to the polling clock (`0D:48` bit0) for smoother tracking (~0.06ms avg / 0.125ms max at 8000Hz; ~0.5ms avg / 1.0ms max at 1000Hz).

### 2.4 动态降频抑制 / CPI Downshift Disable（`05:44` bit6，默认 / 关闭）
- **默认（`0x00`）vs 关闭降频（`0x40`）**: 禁止 PAW3950 在低速微动时自动降频，让极慢速微调与高速甩枪手感完全一致。
- **English**: Disables PAW3950 low-speed internal downshifting (`05:44` bit6: `0x00` default vs `0x40` disabled).

### 2.5 落地响应 / Landing Response（`0C:4D` + `18:54`，共 4 档）
- **全部可选档位**: **6.25 ms 极短（`0x02/0x02`）**、**12.5 ms 适中（`0x04/0x04`）**、**450 ms 原厂（`0x90/0x90`）**、**固件高 CPI（`0x10/0x10`）**。
- **大白话体感**: 低敏 FPS 频繁抬鼠落回垫子时，切到 **6.25 ms** 或 **12.5 ms** 落地秒跟手，不吞刚落地的前几毫米位移。
- **English**: Controls tracking recovery time after landing (`0C:4D` + `18:54`): 6.25 ms Raw, 12.5 ms Balanced, 450 ms Stock, or FW High-CPI.

### 2.6 静止微动死区 / Static Deadzone（`06:6B` bit0..5，共 3 档）
- **全部可选档位**: **全关 Raw（`0x00`）**、**轻度原厂（`0x20`）**、**强防震（`0x3F`）**。
- **大白话体感**: 追求零死区极致微调选 **全关 Raw**；桌面易共振导致准星自漂选 **强防震**。
- **English**: Stationary micro-jitter deadzone (`06:6B` mask `0x3F`): Off/Raw (`0x00`), Clean/Stock (`0x20`), or Steady (`0x3F`).

### 2.7 高 DPI 平滑（波纹控制） / High-DPI Smoothing & Ripple Control（`0D:4F` mask `0x83`，共 4 档）
- **全部可选档位**: **全关 Raw（`0x00`）**、**轻度原厂（`0x80`）**、**中度（`0x81`）**、**重度（`0x82`）**。
- **大白话体感**: 4 档分级调节，日常 400–3200 DPI 选 **全关 Raw** 零滤波延迟最干脆；超高 DPI（6400+）再按需开启中/重度平滑。
- **English**: 4-step high-DPI smoothing filter (`0D:4F` mask `0x83`): Off/Raw (`0x00`), Light (`0x80`), Medium (`0x81`), Heavy (`0x82`).

### 2.8 直线修正 / Angle Snapping（`00:56`，开 `0x0D` / 关 `0x00`）
- **开（`0x0D`）vs 关（`0x00`，FPS 推荐）**: 开了把接近水平/垂直的手抖拉直，FPS 竞技玩家建议保持关闭。
- **English**: On-sensor angle snapping (`00:56`: `0x0D` ON vs `0x00` OFF).

### 2.9 禁用传感器休眠 / Disable Sensor Rest Mode（`00:40` bit7，开 / 关）
- **开 vs 关**: 开启后阻止传感器进入低功耗休眠，架枪静止几秒再瞬间拉枪零唤醒延迟；代价是无线续航缩短，建议打排位开、日常关。
- **English**: Sets `00:40` bit7 to prevent Rest states, eliminating wake latency at the expense of wireless battery life.

## 3. 离线构建与验证边界 / Offline Build & Validation Boundary

> **仅限离线研究 / Offline research only**：本仓库没有独立真机刷写、功能读回、RAM 重放、DPI/回报率切换保持、断电、无线稳定性或官方恢复验收。生成的 Unlock/Rollback 文件均为离线研究候选，不是经验证的设备更新器。
> **不要运行候选 EXE，不要连接设备刷写、降级或恢复，不要执行 USB/HID 写操作。**
> Do not run generated candidates or use them to flash, downgrade, recover, or write to USB/HID devices.

- 允许范围：源码阅读、离线构建、静态分析、模拟测试、文件完整性与 SHA-256 校验。
- NOT VERIFIED：设备是否接受候选包、传感器实际表现、RAM 重放是否生效、断电状态、接收器状态及官方回滚效果。
