# ViperMiniSE · 2026-12-30 离线批次 / Offline inventory

未做真机验证。以下仅核对本批本地文件，不代表所有历史版本或其他构建环境。非官方项目，不提供厂商固件下载。

| 文件 / File | Bytes | SHA-256 | 证据 / Evidence |
|---|---:|---|---|
| `ViperMiniSE_009F009E_FrameSync_MaxRF8dBm_v1.99.00.exe` | 4615560 | `61c62ebafb83a4b5998f496624340a2d0ac105cf1af2fbb7718f746c108e4cbd` | double-build |
| `ViperMiniSE_009F009E_FrameSync_v1.99.00.exe` | 4615558 | `523f420f2cde483e0cabb1ca0c179176a5bc1a52be9d494a36bf873def373ff7` | double-build |
| `ViperMiniSE_009F009E_Rollback_v1.05.00.exe` | 4613946 | `acc2da32d2164fb65b427872f492e0bbae73e888ccaf7afab992b4a69c2c300c` | reference-match |

仅校验同名、同批次文件。PowerShell：`Get-FileHash -Algorithm SHA256 -LiteralPath 文件路径`。校验失败请停止使用。

**double-build**：核对原厂输入后，同一台 Windows 主机、两份干净源码、分离的输出与缓存，逐字节一致。不是跨平台或两种编译器复现。 / Two isolated builds on one host, byte-identical.

构建入口：`build_vmse_framesync.py`。原厂输入：`ViperMiniSignatureEdition_009F009E_FirmwareUpdater_v1.05.00_r1.exe`，SHA-256 `eeb7aa01cb2dbdd01f584ff487e246abf402588a009dc5c699b7d6bf788c60a0`。

本批双构建项与 12 月 27 日对应文件逐字节一致。旧参考记录保留在 Git 历史中。

**reference-match**：对应仓库既有 SHA-256，未在本轮重新构建。 / Matched the existing reference, not rebuilt in this round.

[本批清单](SHA256SUMS_OFFLINE.txt) · [机器可读记录](offline-bundle.json) · [仓库说明](README.md)
