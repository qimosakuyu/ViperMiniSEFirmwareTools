# 毒蝰迷你 SE (009F/009E) 离线固件解放工具（v1.05.00_r1）

本仓库为 毒蝰迷你 SE (009F/009E) 的离线 0B:86 持久化 SPI 钩子固件源码、Unicorn ARM Cortex-M4 仿真测试与离线打包脚本。

## 核心架构
- 传感器：Focus Pro 30K (PAW3950)
- 0B:86 钩子：0x00012F00 (480/490 B)
- 模式切换回放：0x000131BC (206/488 B)
- 持久化 SRAM：0x2003F000 (VMSE)（16 槽位，支持 op=1 写入/op=2 读取/op=3 清空/op=4 查询）
- 兼容性提示：RazerConfig v1.0.7 已原生开启 DEV_SPI_ALLOW，刷完即用。

## 成品与校验
- 解放包：ViperMiniSE_009F009E_Unlock_v1.99.00.exe（门禁版本 1.99.00，SHA-256：23ccf0faf90dff9b77b6c4c4d43fe45f5588170b832b6bcd5eb8d6f885ed61a7）
- 回滚包：ViperMiniSE_009F009E_Rollback_v1.05.00.exe（门禁版本 9.99.99，Dev1/Dev2 100% 原厂，SHA-256：acc2da32d2164fb65b427872f492e0bbae73e888ccaf7afab992b4a69c2c300c）

## 状态声明
- 离线 Unicorn 11/11 仿真通过、SFX 回读通过（physical_confirmation: false，尚未实机刷写验证）。
