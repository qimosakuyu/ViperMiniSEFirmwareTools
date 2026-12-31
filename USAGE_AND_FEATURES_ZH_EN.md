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

## 2. 功能详解（源码寄存器候选与验证边界 / Source Candidates & Evidence Boundary）

### 2.1 本仓库源码候选能力与 RAM 重放路径（毒蝰迷你 SE · 009E/009F · PAW3950 · v1.05.00_r1 基线）
- **源码候选能力**：离线源码包含 `0B:86` SPI 命令路径、最多 16 槽 RAM 重放结构及多项 PAW3950 参数候选；设备是否接受命令、模式切换是否重放、帧率/延迟/功耗及硬件帧同步效果均未完成真机验证。
- **配套驱动源码路径**：RazerConfig 包含 `DEV_SPI_ALLOW` 设备分支；本型号识别、命令接受与硬件功能效果尚未完成真机验证。
- **源码候选（RAM 重放）**：源码包含最多 16 个参数槽位及模式切换后的重放路径；DPI/回报率切换是否保留、设备是否接受重放以及断电后的状态均未完成真机验证。
- **English**: Source contains a candidate `0B:86` SPI path and 16-slot RAM replay table. DPI/mode-switch persistence, device acceptance, and behavior after power-off are **NOT VERIFIED**.

### 2.2 传感器扫描帧率预设 / PAW3950 Sensor FPS Presets（`07:42` + `06:53` + `06:62`，共 8 档）
- **源码候选值**:
  1. **20,000 FPS 目标值候选**（`0x11, 0x01, 0x01`）：源码映射目标寄存器值；实际采集帧率、动态降频行为、延迟及功耗均未实测。
  2. **13,000 FPS 目标值候选**（`0x1A, 0x01, 0x01`）：实际帧率稳定性、手感和续航影响均未验证。
  3. **动态字段候选**（`0x28, 0x03, 0x02`）：设备是否按手速变频及其策略均未验证。
  4. **Factory-high 字段候选**（`0x14, 0x01, 0x01`）：与零售原厂参数是否一致及实际效果均未验证。
  5. **运行时模式表候选 4 档**：固件高帧（`0x14, 0x02, 0x02`）、固件高 CPI（`0x25, 0x01, 0x01`）、固件模式 2（`0x28, 0x01, 0x01`）、固件低功耗（`0x28, 0x02, 0x01`）。
- **English**: Source maps eight candidate PAW3950 register triplets (`07:42`, `06:53`, `06:62`). Device acceptance, actual capture rate, dynamic scaling, latency, and battery impact are **NOT VERIFIED**.

### 2.3 硬件移动同步 / Motion Sync（`0D:48` bit0，开 / 关）
- **开了有什么用（ON）**: 源码包含采样同步设置候选；设备端是否执行、抖动变化与轨迹效果均未测量。
- **关了有什么用（OFF）**: 源码选择异步采样候选；半个轮询周期是理想相位估算，不是端到端延迟实测。
- **English**: Requests SPI frame-sampling alignment to the polling clock (`0D:48` bit0). Device behavior, tracking jitter, and end-to-end latency are **NOT VERIFIED**; phase estimates are not measurements.

### 2.4 动态降频抑制 / CPI Downshift Disable（`05:44` bit6，默认 / 关闭）
- **默认（`0x00`）vs 设置候选（`0x40`）**: 源码包含 PAW3950 `05:44` bit6 候选；设备是否接受、内部降档行为与不同速度下的灵敏度变化均未实测。
- **English**: Source maps a PAW3950 `05:44` bit6 candidate (`0x00` / `0x40`). Hardware acceptance and CPI downshift behavior are **NOT VERIFIED**.

### 2.5 落地响应 / Landing Response（`0C:4D` + `18:54`，共 4 档）
- **源码候选值**: `0x02/0x02`、`0x04/0x04`、`0x90/0x90`、`0x10/0x10`。这些值对应代码映射；6.25/12.5/450 ms 等标签未经实体设备时序测量，不能视为实测恢复时间。
- **参数说明**：这些寄存器值仅为源码候选映射；实际恢复时间、首段位移丢失与轨迹变化均未完成真机验证，不作档位推荐。
- **English**: Source maps candidate values for landing response (`0C:4D` + `18:54`). The 6.25/12.5/450ms labels are not hardware timing measurements; actual tracking recovery is **NOT VERIFIED**.

### 2.6 静止微动死区 / Static Deadzone（`06:6B` bit0..5，共 3 档）
- **源码候选值**: **全关 Raw（`0x00`）**、**轻度原厂（`0x20`）**、**强防震（`0x3F`）**。
- **大白话体感**: 源码提供 Raw/Stock/Steady 三组死区候选；桌面振动抑制、微动阈值与光标漂移效果均未完成真机测量，不提供档位推荐。
- **English**: Source maps three candidate values for `06:6B` (`0x00`, `0x20`, `0x3F`). Deadzone thresholds, jitter suppression, and tracking effects are **NOT VERIFIED**.

### 2.7 高 DPI 平滑（波纹控制） / High-DPI Smoothing & Ripple Control（`0D:4F` mask `0x83`，共 4 档）
- **源码候选值**: **全关 Raw（`0x00`）**、**轻度原厂（`0x80`）**、**中度（`0x81`）**、**重度（`0x82`）**。
- **大白话体感**: 源码映射四档候选值；滤波行为、端到端延迟及不同 DPI 下的效果均未完成真机测量，不提供 DPI 档位推荐。
- **English**: Source maps four candidate values for `0D:4F` (`0x00`, `0x80`, `0x81`, `0x82`). Hardware acceptance, filtering behavior, and latency effects are **NOT VERIFIED**.

### 2.8 直线修正 / Angle Snapping（`00:56`，开 `0x0D` / 关 `0x00`）
- **开（`0x0D`）vs 关（`0x00`）**: 源码包含角度修正候选值；实体设备是否执行预测滤波、轨迹变化及竞技影响均未实测，不作使用推荐。
- **English**: Source maps angle-snapping candidate values at `00:56` (`0x0D` / `0x00`); hardware behavior and tracking effects are **NOT VERIFIED**.

### 2.9 禁用传感器休眠 / Disable Sensor Rest Mode（`00:40` bit7，开 / 关）
- **开 vs 关**: 源码请求设置 `00:40` bit7；设备是否接受、Rest 状态、首帧唤醒延迟和无线续航变化均未完成真机验证，不提供使用推荐。
- **English**: Requests a change to `00:40` bit7. Device acceptance, Rest-state transitions, wake latency, and battery impact are **NOT VERIFIED**.

## 3. 离线构建与验证边界 / Offline Build & Validation Boundary

> **仅限离线研究 / Offline research only**：本仓库没有独立真机刷写、功能读回、RAM 重放、DPI/回报率切换保持、断电、无线稳定性或官方恢复验收。生成的 Unlock/Rollback 文件均为离线研究候选，不是经验证的设备更新器。
> **不要运行候选 EXE，不要连接设备刷写、降级或恢复，不要执行 USB/HID 写操作。**
> Do not run generated candidates or use them to flash, downgrade, recover, or write to USB/HID devices.

- 允许范围：源码阅读、离线构建、静态分析、模拟测试、文件完整性与 SHA-256 校验。
- NOT VERIFIED：设备是否接受候选包、传感器实际表现、RAM 重放是否生效、断电状态、接收器状态及官方回滚效果。
