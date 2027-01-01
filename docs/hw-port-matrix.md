# K90 HackiOS 硬件驱动移植矩阵

> **2027-01-01 UniXNU 部署状态**：表中的 `device-verified` 是 HackiOS 侧驱动移植与上机证据；UniXNU 当前已在 256 GiB `unixnu` 分区完成 B 槽部署，可启动到 iOS 锁屏，但锁屏后设备失去 USB 并停止响应。完整 UniXNU 进度以 [porting.toml](../porting.toml) 和 [unixnu-install.md](unixnu-install.md) 为准。


状态：`planned` / `ported-build` / `device-verified`。只有真机日志通过后才标 `device-verified`。
硬件事实来源：HackiOS K90 内核 `xnu/files/bsd/dev/annibale`（213 文件）、`bsd/dev/adreno8`（17 文件）、`iokit/Kernel` 自定义驱动，以及 K90 真机 Android DT/固件核验记录（`k90-gpu/NativeMetal/docs/k90/device-verify-2026-12-30.md`）。完整文件清单见 `docs/hackios-hardware-inventory.txt`。

| 优先级 | 子系统 | HackiOS 源（代表文件） | 目标落点 | 依赖 | 状态 |
| --- | --- | --- | --- | --- | --- |
| P0 | GPU A830 | `bsd/dev/adreno8/*`、`iokit/Kernel/AnnibaleGPU.cpp`、`AnnibaleGPUSubmit.inc`、`AnnibaleGPUWait.inc`、`AnnibaleGPUMemory.inc` | `drivers/HackiosPort/xnu/bsd/dev/adreno8`、`drivers/HackiosPort/xnu/iokit/Kernel/AnnibaleGPU.cpp` | SMMU/RPMh/PMIC/时钟/嵌入式固件 | device-verified（步骤 1–23，GMU/HFI/CP/SMMU/BO；`AnnibaleGPU registered with A830 BOs and standard HWSCHED submission`） |
| P0 | 显示硬件路径 | `MiniIOMobileFramebuffer.cpp`、`MiniFramebuffer*.inc`、`MiniAppleARMBacklight.cpp` | `drivers/HackiosPort/xnu/iokit/Kernel/Mini*` | GPU scanout、DPU/DSI、显示 SMMU、面板电源 | device-verified（DCS/DSI/DPU 初始化、1206x2622→1156x2510、120Hz、双缓冲 flip；用户态 SpringBoard/backboardd 仍被 watchdog 终止，无 swap 帧） |
| P0 | 电源/时钟/PMIC | `annibale_rpmh.c`、`annibale_spmi_adc5.c`、`annibale_battery*.c`、`annibale_charger_*.inc`、`annibale_cpufreq.c` | `annibale_rpmh.c`、`annibale_spmi_adc5.c`、`annibale_battery_state.c` + 兼容支持层 | 无（SoC 基础） | device-verified（RPMh 参与 GPU；PMIC SPMI arbiter/通道读取、PMK8550 power 与 PM8550 GPIO6 按键链路已上机；ADC/电池状态未启动；cpufreq/charger 待接） |
| P0 | SMMU/IOMMU | `annibale_apps_smmu.c`、`annibale_apps_smmu_private.h`、`adreno8_smmu.c`、显示 SMMU | `drivers/HackiosPort/xnu/bsd/dev/adreno8/adreno8_smmu.c`、`annibale_apps_smmu.c` | 无（SoC 基础） | device-verified（GPU SMMU 上下文/L2 映射 366 页校验；全局 apps_smmu 仍待扩展） |
| P0 | 触摸/HID/按键 | `annibale_goodix.c`、`annibale_input.c`、`annibale_hid_parser.h`、`annibale_buttons.c`、`annibale_ext_hid_dev.inc` | `annibale_input.c`、`annibale_goodix.c`、`annibale_buttons.c`、`annibale_wake_pin.c` | GPIO/TLMM、RPMh/PMIC、QcomGeniSpi（当前软件驱动 SPI） | device-verified（Goodix BERLIN 9916K 就绪，1156x2510，IRQ162；PMIC arbiter 0x70020000，800/600 通道，power/vol-up/vol-down 步骤 5 完成） |
| P0 | 背光/触感/电池 | `MiniAppleARMBacklight.cpp`、`annibale_haptic.c`、`annibale_battery.c`、`annibale_spmi_adc5.c` | `MiniAppleARMBacklight.cpp`、`annibale_haptic.c` + 兼容桩 | PMIC/SPMI/RPMh | device-verified（背光 1/155/776 nits；haptic 通道 577/578/648/649/650、driver 5.1、pattern 5.1、boost 1.1 读取通过（haptic=1 只读）；电池/ADC 待接） |
| P1 | USB | `AnnibaleUsb*.inc/.h/.cpp`、`annibale_usbc_*.h` | `drivers/HackiosPort/usb`，参考 `QcomDwc3` | SMMU、PMIC、USB PHY/repeater | planned |
| P1 | 存储 | `annibale_ufs.c`、`annibale_ufshc.c`、`annibale_ufshc_*.inc`、`annibale_apfs_check*.c` | 以现有 `NativeUfs` 为主，补 RPMB/UIC/写路径 | UFS/SMMU/RPMh | planned |
| P1 | Wi-Fi | `annibale_apple80211.c`、`annibale_sta.c`、`annibale_net.c`、`AnnibaleWLAN.cpp` | 参考 `Ath12kWifi` 的 IOKit/80211 适配 | PCIe、SMMU、PMIC | planned |
| P1 | 蓝牙 | `annibale_bt*.c`、`AnnibaleBT.cpp` | 参考 `QcaBluetooth` | UART/GENI、SMEM/QRTR | planned |
| P1 | 音频/ADSP | `annibale_adsp*.c`、`annibale_audio*.c`、`annibale_mic.c` | 参考 `NativeIOA2Audio` | ADSP/GLINK/IPCC/SMMU | planned |
| P2 | 基带/IPA | `annibale_modem*.c`、`annibale_ipa*.c`、`annibale_qmi.c`、`annibale_qrtr.c`、`AnnibaleBaseband*.cpp` | 参考 `QcomBaseband`/`QcomSdx70Baseband` | SMEM/QRTR/IPA/SMMU/PMIC | planned |
| P2 | 相机/视频/JPEG | `annibale_camera*.c`、`annibale_iris*.c`、`annibale_jpeg_dev.inc`、`annibale_torch.c`、`MiniAppleJPEG.cpp` | `annibale_torch.c` | ADSP、SMMU、相机时钟/GPIO | ported-build（手电 `/dev/annibale-torch`、flash 0x18/0x7、通道 617 已上机；相机/Iris/JPEG 待接） |
| P2 | 传感器/NFC/指纹 | `annibale_sensors.c`、`annibale_nfc.c`、`annibale_fp*.c`、`annibale_goodix.c` 指纹部分 | `annibale_nfc.c`、`annibale_sensors.c`、`annibale_fp.c` | SPMI/GPIO/I2C、SPU、QRTR | device-verified（NFC 节点；sensors `/dev/annibale-sensors`，GLS6151 0x31/SE12/GPIO16-17、STK6A2X 0x47/SE10/GPIO8-9 探测通过；指纹 `/dev/annibale-fp` 已注册（mesa=1），QSEE/生物识别为桩） |
| P2 | 系统安全/杂项 | `annibale_guard.c`、`annibale_image.c`、`AnnibaleNVRAM.cpp`、`AnnibaleSMC.cpp`、`AnnibaleSPU.cpp` | `AnnibaleSMC.cpp`、`AnnibaleBattery.cpp`、`AnnibaleSPU.cpp`、`AnnibaleNVRAM.cpp` | KeyStore/AMFI | ported-build（AppleSMC 已发布；AnnibaleBattery 已链接并可启动；SPU/NVRAM 已链接，SPU 启动为桩） |

## 统一实现约定

- 不修改 `UniXNU/UniXNU`、`UniXNU/XnuPrelink` 上游；源文件放设备仓 `drivers/HackiosPort/`，通过 `scripts/build-*.py` 用 XNU 编译记录生成 late archive，或通过最小化设备补丁接 XNU 核心钩子。
- 每个驱动必须有独立开关（boot arg 或 config）、失败即停的保护、真机日志计数；无开关的高风险初始化不得进入启动路径。
- 固件使用目标机 `/vendor/firmware`、`/odm/firmware` 实测版本（GMU/SQE/AQE/ZAP 哈希见 GPU 硬件事实表），不直接使用 HackiOS 仓库的 linux-firmware 版本。
- GPU/显示优先验收，其他子系统按 P0→P2 串行推进；每项更新本矩阵并保留旧 boot.img 回退点。
