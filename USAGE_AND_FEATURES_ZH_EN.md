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
- **大白话解释（断电边界）**: 刷完解锁固件后，鼠标开机默认保持原厂手感；你在 RazerConfig 里调好的全部传感器高级设置（最多记住 16 条）缓存在鼠标内存（RAM）中，切换 DPI 或回报率都不会冲掉。但因为没有写入 Flash，**鼠标彻底关电源开关或没电重启后会恢复原厂默认**，重开 RazerConfig 点一下配置档即可一键写回。
- **English**: Adds a safe `0B:86` live SPI bridge (op=1/2/3/4) plus a 16-slot RAM replay table so your RazerConfig tweaks survive DPI/mode switches. Volatile across full power-off; baseline 0B:86 package omits hardware Frame Sync (use build_vmse_framesync.py in this repo for the offline-verified Frame Sync variant; no physical flash test).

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

## 3. 使用说明与安全回滚 / Usage & Safe Rollback Guide

### 中文刷写与回滚步骤
1. 本仓库遵循零专有文件分发原则，**不在 Releases 分发预打包 EXE**。请先自备对应型号的雷蛇官方原版升级器，在本机运行 `build_vmse_exe_offline.py` 合成解锁包与官方回滚包，并核对 `release-checksums.json` / `SHA256SUMS_PACKAGES.txt` 中的 SHA-256。
2. **关闭所有鼠标软件并有线直连**：刷写前请先完全退出 **Razer Synapse（雷云）**、**RazerConfig** 以及其他所有鼠标控制软件，避免占用 USB HID 通道；按更新器提示先关闭鼠标电源，再用随附 USB 线将鼠标直连电脑主板后置 USB 口（不要经过不稳定拓展坞）。
3. **只点右侧「鼠标」更新，严禁点左侧或接收器**：打开双设备更新器后，**只选择并点击右侧的鼠标本体进行更新，绝对不要点击左侧或无线接收器（Dongle）**（本项目补丁仅修改鼠标固件，接收器固件 100% 未动）；刷写过程中切勿拔线或断电。
4. **刷完直接关闭即可**：进度条走完 **1% → 100%** 并自动重启后，**无论界面显示「更新完成」还是重新退回「需要更新。」，都直接关闭更新器即可继续使用**（旧版 `livehook` 构建未修改固件本体内上报的版本号，刷完重启后更新器退回「需要更新。」、**RazerConfig** 仍显示原厂版本号属正常现象；新版 Frame Sync 构建已同步上报 `v1.99.00`）。
5. **验证与使用**：打开配套轻量驱动 **RazerConfig**（https://github.com/qimosakuyu/RazerConfig），修改任意高级传感器项并点击「应用」，看到底部提示「已回读确认」即代表解锁固件已生效（切勿仅凭固件版本号判断是否刷成功）。
6. **一键回滚官方原厂**：任何时候想恢复原厂固件，关闭所有鼠标软件后运行配套的 `Rollback` / `StockRollback` 官方回滚包，同样只刷鼠标端，进度走到 100% 重启后关闭更新器即可刷回离线校验一致的官方代码段（实机是否允许降级及恢复需自行验证）。

### English Flashing & Rollback Guide
1. Following our zero-vendor-binary policy, **no pre-built EXE is distributed in Releases**. Obtain the official Razer stock updater independently, run `build_vmse_exe_offline.py` locally to build the unlock and rollback updaters, and verify SHA-256 checksums against `release-checksums.json` / `SHA256SUMS_PACKAGES.txt`.
2. **Close all mouse software & connect wired directly**: Fully exit **Razer Synapse**, **RazerConfig**, and any other mouse utilities before flashing. Power the mouse off if prompted, then plug it directly into a motherboard rear USB port with the stock USB cable (avoid unstable USB hubs).
3. **Update the right-side Mouse tab ONLY — NEVER touch the left/Dongle side**: On dual-device updaters, **only select and update the mouse on the right; never click Update on the left/dongle side** (patches modify mouse firmware only; dongle firmware is 100% untouched). Never unplug during flashing.
4. **Close the updater once 100% finishes**: After progress runs **1% → 100%** and the mouse reboots, **close the updater regardless of whether it says "Update Complete" or loops back to "Update Required"** (Legacy `livehook` builds leave internal firmware version bytes untouched so looping back to "Update Required" and showing the stock version in **RazerConfig** is normal; newer Frame Sync builds report `v1.99.00`.)
5. **Verify & configure**: Open **RazerConfig** (https://github.com/qimosakuyu/RazerConfig), apply an advanced sensor setting, and confirm readback verification succeeds (do not rely on the displayed firmware version alone).
6. **Stock Rollback**: To write offline-verified stock firmware sections (real-hardware downgrade/rollback unverified) at any time, close all mouse software, run the companion `Rollback` / `StockRollback` updater for the mouse only, and close the updater once 100% completes and the mouse reboots.

> **验证说明 / Verification Notice**: 所有构建、反汇编/模拟测试及校验均在离线环境完成；未标注实机验证的版本默认 `physical_confirmation: false`，刷机前请务必保留对应官方回滚包。 / All builds, emulation tests, and checksum audits are performed offline; unless explicitly stated otherwise, `physical_confirmation: false`—always keep the stock rollback package on hand.
