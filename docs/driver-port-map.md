# K90（annibale）UniXNU 驱动移植对照

静态梳理，2026-12-24。目的：把 HackiOS 在 K90 上已经跑通的驱动，与 UniXNU 现有可复用组件（尤其是同 SoC 的 OnePlus 13T / Pagani 端口和 SM8750 公共层）逐项对上，给出推荐路线、优先级和适配边界。

## 结论

K90 的驱动移植不需要从零写，但也不适合把 HackiOS 的内核驱动整块搬进 UniXNU。

1. **首选骨架是 UniXNU 的 SM8750 组件**：`UniXNU-sm8750-common` 提供 SoC 级资源、GCC/UFS、SMMU、RPMh、GPUCC/GMU 等代码；`IssacL04/UniXNU-Pagani-Drivers` 提供 SM8750 的 UniXNU 原生驱动（NativeUfs、NativeMobileDisplay、PaganiPanel、PaganiInput、Adreno830、PaganiAdsp、PaganiAudio、PaganiBattery、PaganiUsb、PaganiWifi、PaganiBt、PaganiSensors、PaganiCamera、PaganiHaptics 等）。这些组件已经按 UniXNU 的组件模型、XNU 补丁、ADT/设备树和预链接方式组织，比 HackiOS 的整内核驱动容易接。
2. **HackiOS 的 K90 代码是“硬件事实与协议参考”**：它的 `xnu-12377.121.6` 与我们的 iPadOS 27 内核同源，K90 的寄存器、时钟、电源轨、GPIO、固件路径、协议状态机都在 `hackios-xnu-kernel` 里验证过，可直接抄数值和流程；但它的驱动是以编译进内核 + sysctl/devfs + 自定义 IOKit 服务的形态写的，和 UniXNU 的组件/kext/kit 架构不兼容。
3. **先把“能进内核、能显示、能触摸、能挂根卷、能用 USB”这条最小链打通**，再上 GPU、Wi-Fi/BT、音频、基带、相机。GPU 和基带是最大的两块，前者直接影响桌面性能，后者工作量最大且可以独立推进。

## 参考基线

| 来源 | 位置/提交 | 用途 |
| --- | --- | --- |
| HackiOS K90 内核 | `/home/icecat/k90-nx-port/hackios-xnu-kernel`，`04a9be8` | K90 硬件驱动、寄存器/电源/固件参数与已验证行为 |
| HackiOS K90 用户态 | 同工作区 `hackios-xnu-userland`（当前分支） | 音频 HAL、相机服务、输入服务、Metal 驱动参考 |
| UniXNU SM8750 公共层 | `out/feeds/UniXNU-sm8750-common-9c94b128`；来源 `IssacL04/UniXNU-sm8750-common` | GIC/定时器、UFS/GCC、SMMU、RPMh、GPUCC/GMU、SoC 设备树 |
| OnePlus 13T 端口 | `IssacL04/UniXNU-Pagani-Drivers` `c888efd`；设备仓 `a84204ec` | 同 SoC 的完整 UniXNU 驱动/组件实现（iPadOS 17 基线） |
| OnePlus 13T 新版参考 | `Shad0w23333/UniXNU-OnePlus13T` | SM8750 的 Adreno830、电池、相机、传感器等较新移植 |
| 本设备仓 | `/home/icecat/UniXNU-annibale` | 板配置、DTS、板级 patch、打包 |

注意：Pagani 的驱动栈主要按 iPadOS 17.7.11 (21H461) 验证，K90 用的是 `ipados-27.0.1-24A446`（arm64e）。驱动逻辑大多可复用，但涉及 IOKit 类布局、HID/display 虚表、预链接 ABI 的部分要在 27 上复核，参考 HackiOS 的 `ios26-27-kernel-abi` 分析。

## 子系统对照

优先级：P0 当前内核早期启动之后的第一批；P1 进最小图形/输入/存储；P2 系统可用；P3 完整体验。

| 子系统 | 优先级 | HackiOS K90 参考 | UniXNU 可用组件/路线 | 判断与适配重点 |
| --- | --- | --- | --- | --- |
| 早期内核/控制台 | P0 | `docs/plan/architecture.md`、`xnu/files/osfentry`；UEFI 菜单/按键 | `ArmDTPlatform`、`ArmCpu`、`BootProgress`、`Stage7Probe`（Pagani） | 先过 `5bca8e9f` 及后续 early-boot panic，到 `bsd_init`。`BootProgress` 能提供内核早期文本输出与 panic 显示，比只靠 panic 屏好用；K90 目前只有串口节点 `0x a9c000`，GENI 控制台要等时钟驱动，短期仍靠 panic 屏/屏幕诊断。 |
| 显示（最小 CPU 呈现） | P1 | UEFI DisplayDxe 已初始化 P11 面板；`iokit/Kernel/MiniIOMobileFramebuffer.cpp` | `GopFramebuffer`（UEFI GOP，sheng 验证） | 最快路径：UEFI 已交出 `0xfc800000`、1156×2510、stride 4624、32bpp 的 framebuffer；先用 `GopFramebuffer` 提供 CPU 合成，不需要重写 MDP/DSI。需给组件提供 GOP 信息与显示电源回调（初始可为空）。 |
| 显示（面板/背光/scanout） | P1/P2 | `MiniAppleARMBacklight.cpp`（DCS 0x51/0x28/0x29、亮度曲线）；面板初始化在 UEFI `DisplayDxe` | `NativeMobileDisplay`（Pagani，SM8750 DPU/DSI、CPU/GPU scanout、TE 对齐）；`PaganiPanel`（AppleARMBacklight 子类、DCS 亮度/开关） | `NativeMobileDisplay` 的 DPU/DSI 框架可复用，但要写 K90 的面板配置：P11（NT37801 类，1156×2510，cmd mode + DSC）、reset GPIO98、TE GPIO86、双 DSI、显示 SMMU CB 0x800/0x801。`PaganiPanel` 的面板表是 OnePlus 13T 的 AA594_P_7，要换成 K90 亮度范围/命令；`MiniAppleARMBacklight` 可作 ABI 与 DCS 行为参考。 |
| 触摸 | P1 | `bsd/dev/annibale/annibale_goodix.c`（GT9916K、QUP1 SE2、SPI 15MHz、GPIO161/162）、`annibale_input.c`、`annibale_touch_bus_private.h` | `QcomGeniSpi`（GENI SPI 控制器）、`PaganiInput`/`NativeHidInput` 的 IOHID 上报框架 | `QcomGeniSpi` 可复用；触摸协议要新写一个 Goodix GT9916K 组件或在 `PaganiInput` 外部加一个 source：SPI 帧、固件/配置加载、触点报告、功耗 GPIO；HID 描述符/事件派发参考 `PaganiInput`。K90 的触摸是 SPI 不是 I2C，别直接套 `ShengNovatekTouch`/Pagani 的 S3910。 |
| 按键 | P1 | `annibale_buttons.c`（音量/电源/PMIC）；UEFI 已有 SPMI PMIC keypad | `PaganiInput` 的 PMIC PON/GPIO 按键逻辑（基于 Sm8750Platform/SPMI） | K90 的 PMIC/GPIO 映射和 Pagani 不同（按键引脚、PON 位）；UEFI 按键驱动已验证 PWR/VOL±，内核只需把同样的键值转成 IOHID 键盘事件（音量/电源/静音）。 |
| 存储（UFS/根卷） | P1 | `annibale_ufs.c`、`annibale_ufshc.c` + `annibale_ufshc_*.inc`、`annibale_disk_nodes.inc`、`annibale_apfs_check*.c` | `NativeUfs`（Pagani；SM8750 UFS + SMMU/DMA + root 读取）、`NativeRamBlock`（已选）、`VerifiedRoot`（已选） | `NativeUfs` 是最合适的起点：同 SM8750 UFS 控制器、同 GccUfs/SMMU 代码，已有 root 卷读取与分区查找。K90 要提供自己的 UFS 节点（0x1d84000）、PHY/时钟/中断、SMMU SID、分区布局（Android A/B 槽、UniXNU 数据分区）与 root 卷策略。HackiOS 的 UFS 驱动可用来核对 K90 的 UIC 配置、RPMB、复位/时钟时序和分区名。 |
| 电池/充电/电源 | P2 | `annibale_battery.c`（BQ27Z561 @ QUP1 SE5 0x55）、`annibale_battery_power.inc`、`annibale_battery_state.c`、`annibale_rpmh.c`（CMD_DB/RSC）、`annibale_cpufreq.c`（SCMI 性能域） | `ShengPlatformPower`（PMGR）、`PaganiBattery`（IOPMPowerSource + 电量计/充电器）、`Sm8750Platform` 的 `Rpmh.h`/`PeripheralIO.h`、`PaganiUsb` | 先做最小电量计（BQ27Z561）与 `IOPMPowerSource`，再补 SC8585 充电器/HL7603/PMIH010x 与 USB 检测。`PaganiBattery` 的 I2C 电量计和 charger 状态机结构可复用，但 K90 的 gauge/charger 型号与 I2C 实例（SE5/SE6）不同；HackiOS 的电压/电流/温度换算和充电曲线是 K90 的真值参考。cpufreq 走 CPUCP/SCMI，先把 CPU 在线跑稳，再谈调频。 |
| USB | P1/P2 | HackiOS 主要是 UEFI 提供的 USB；内核 `annibale_battery.c` 会读取 DWC3 状态用于充电检测 | `QcomDwc3`（DWC3 XHCI/XDCI + PM8550B repeater + QMP PHY，sheng 验证）、`PaganiUsb`（SM8750 M31 PHY + PMIH010x repeater） | 用 `PaganiUsb` 的 SM8750 胶合层 + `QcomDwc3`；K90 的 USB 资源（DWC3 基址、PHY、repeater、SMMU SID、Type-C）从 K90 设备树取。USB 是 usbmux/日志/调试的关键，但可等显示和根卷之后做。 |
| Wi‑Fi | P2 | `annibale_lx.c`（ath12k 内核侧）、`annibale_apple80211.c`、`annibale_sta.c`、`annibale_net.c`、`wifi/lx/`、`iokit/Kernel/AnnibaleWLAN.cpp` | `Ath12kWifi`（WCN7850 build 输入；catalog） + `PaganiWifi` 的 PCIe/MHI/DMA 框架；`PaganiWifi` 本体是 OnePlus 13T 的 `peach`（WCN7880） | K90 是 WCN7850（`kiwi`）走 PCIe RC0（`0x1c00000`），GPIO16/18/19、RPMh 多路供电、32MB `cnss_wlan_region`、MHI+QRTR、Apple80211 接口。PaganiWifi 的 `peach` 表不能照抄；移植 `PaganiWifi` 的启动阶段（电源/PCIe/MHI/固件/DMA）并把芯片表换成 K90/WCN7850，参考 HackiOS `annibale_lx.c` 的 ath12k 接入。 |
| 蓝牙 | P2 | `annibale_bt_probe.c`、`annibale_bt_uart.c`、`annibale_bt_hci.c`、`annibale_bt_ios.c`、`iokit/Kernel/AnnibaleBT.cpp` | `QcaBluetooth`（WCN7850 GENI UART；catalog，sheng 验证） + `PaganiBt`（SM8750 的 BT 上电/固件/H4/IBS 桥） | K90 的 BT 走 QUP2 SE14（`0x898000`，hsuart0），不是 Pagani 的 QUP2 SE6；芯片是 WCN7850（kiwi），Pagani 是 `peach`（WCN7880）的 `ganges`。`QcaBluetooth` 已支持 WCN7850，是首选；`PaganiBt` 只取上电/固件下载/H4/IBS 流程作参考，UART 实例、时钟、GPIO/电源、固件路径全部换成 K90 的值。 |
| 音频/ADSP | P2 | `annibale_adsp.c` + `annibale_adsp_*.inc`（SMEM 0x81d00000、ADSP 0x03000000、GLINK/GPR/IPCRTR）、`annibale_audio.c`、`annibale_audio_amp.c`、`annibale_audio_reach.c`、`annibale_mic.c`；用户态 `audio_plugin.c` | `PaganiAdsp`（SM8750 ADSP/GLINK/QRTR）+ `PaganiAudio`（内核音频服务 + HAL 插件，含 silent backend）+ `PaganiSpeaker`；`NativeIOA2Audio`（通用纯内核音频，xigua 验证） | 先把 `PaganiAdsp` 的 ADSP/GLINK 启动与 `PaganiAudio` 的 silent backend 跑通（iOS 至少看到音频设备），再接 K90 的 AudioReach 拓扑与 TFA9866 功放/麦克风/听筒。K90 的 SMEM/ADSP 地址与 Pagani 都属于 SM8750，但音频拓扑、功放 I2C（hub0 0x36/0x34）和路由不同；HackiOS 的 `annibale_audio*` 与最近听筒路由修复是 K90 的真值参考。 |
| GPU（Adreno 830） | P2/P3 | `bsd/dev/adreno8/*`（27 个文件：GMU/HFI/ZAP/SMMU/BO/context/hwsched/secure/clock/translation）、`iokit/Kernel/AnnibaleGPU.cpp` + GPU inc、`tools/userland-driver/annibalemetal.*` | `Adreno830`（Pagani drivers，源自 Shad0w23333 的 SM8750 移植）、`AdrenoPM4`、`AdrenoFirmware`、`ArmSmmu4K`、`AdrenoMetal`（Turnip）或 `NativeMetal`；`Sm8750Platform` 的 `Sm8750Gmu.c`/`Sm8750GpuPower.c`/`Sm8750GpuSmmu.c`/`Sm8750GpuZap.c` | 最大的驱动工程。Pagani 的 `Adreno830` 是现成的 SM8750 Gen8 内核实现，但板级数据（GPUCC/GMU 基址、OPP 表、SMMU 银行/SID、ZAP 固件、电源轨、带宽投票）要换 K90；HackiOS `adreno8/*` 是 K90 上已跑通的 Gen8 硬件/电源/命令路径参考。用户态先走 Pagani 的 `AdrenoMetal`（metal2vulkan+Turnip）路线，它与 HackiOS 的 RedwoodMetal+Turnip 同源；`NativeMetal` 的 A830 后端目前不是现成的，不能假设直接可用。 |
| 基带（MPSS/IPA） | P3 | `annibale_modem.c` + 大量 `annibale_modem_*.inc`（UIM/NAS/WDS/Voice/WMS/PDC/PIN/SSR）、`annibale_ipa.c` + `annibale_ipa_*.inc`（IPA v5.5、GSI、pdp_ip0..3）、`annibale_qrtr.c`、`annibale_qmi.c`、`annibale_rmtfs` 相关、`AnnibaleBaseband.cpp` + `Baseband*.inc`；用户态 CommCenter 集成 | 主 catalog 的 `QcomBaseband`（SC7180 IPA v4.2 参考，AppleBaseband IOKit 桥），Pagani 没有 SM8750 基带组件 | 工作量最大、也最独立。Pagani 没提供可直接用的 SM8750 蜂窝驱动；K90 的 HackiOS 基带栈是唯一完整的同 SoC 参考（MPSS 启动、QMI/QRTR、UIM/NAS/WDS、IPA/GSI 数据面、双卡）。建议最后一个大阶段做，先把 MPSS 启动 + QMI 服务枚举 + CommCenter 基带管理跑通，再做数据面/通话/短信。 |
| 摄像头 / Iris | P3 | `annibale_camera.c` + `annibale_camera_*.inc`、`annibale_iris.c`/`iris_hfi.c`/`iris_hw.c`/`iris_encode.inc`、`annibale_torch.c`；用户态 `camera_device.c`、`camera_isp.c` | `QcomIris`（SM8550 Iris VPU，catalog；K90 的 Iris 代际需核对）、`PaganiCamera`（仅测试图 + CCI 探 ID）、`PaganiTorch` | 相机是用户态+内核协同工程：HackiOS 的 `annibale_camera.c` 给出了 K90 的 CCI/CPAS/CAMCC/ISP 供电和时钟，用户态已有完整相机服务；UniXNU 侧没有完整的 K90 相机组件可套。先移植摄像头探测/供电/手电（PaganiTorch 模式），ISP/出帧最后做。视频编解码（QcomIris）与相机 ISP 是两件事。 |
| 传感器 | P3 | `annibale_sensors.c` + `annibale_sensors_*.inc`（ALS/近距 gls6151，I2C SE12 0x890000 @0x31；SSC/ADSP） | `PaganiSensors`（SM8750 ADSP sensor PD，QMI 服务 400，主机测试；仍默认关）+ `PaganiAdsp` | K90 的 ALS/近距/加速度计等挂 ADSP SSC 或直连 I2C；PaganiSensors 的 QMI/传感器服务框架可复用，传感器列表、I2C 总线和校准数据要换 K90（参考 HackiOS `annibale_sensors.c` 与 `sensors` 注册表）。 |
| 震动/触觉 | P3 | `annibale_haptic.c` + `annibale_haptic_data.h`/`annibale_haptic_stream.inc`（PMIH010x HV haptics，SPMI v7） | `PaganiHaptics`（SM8750 PMIH010x HAP530_HV、SPMI v7、Apple 触觉集成） | 芯片相同，可高度复用；把 Pagani 的 LRA 参数/波形/板级值换成 K90 的（HackiOS `annibale_haptic.c` 里有 PMIH010x 的 LRA 周期、vmax/imax、go-ip 波形）。 |
| NFC / 红外 / 充电外围 | P3 | 设备树/文档有节点，HackiOS 未全部实现 | 无现成组件 | K90 有 SN-NCI（I2C SE0 0x28）、红外（SPI2 SE15）、SC8585/HL7603 等；等主链完成后再看。 |

## 推荐落地顺序

1. **内核早期启动**（当前）：继续把 `5bca8e9f` 刷上，处理后续 early boot panic，直到 `bsd_init`/launchd。此时不需要任何外设驱动。
2. **最小可见系统**：`GopFramebuffer`（先出 CPU framebuffer）+ `BootProgress`（把内核日志画到屏上）→ `NativeUfs`（挂根卷，替换 `NativeRamBlock` 用于最终 root）+ `NativeMobileDisplay`/面板（如果 GOP 不够）→ `QcomGeniSpi` + Goodix 触摸 + 按键 → USB（`QcomDwc3`/`PaganiUsb`）。
3. **可用系统**：`Adreno830` + `AdrenoMetal` + `Sm8750Platform` GPU 路径（先让 Metal 注册/出帧，不追求 60fps）→ `PaganiBattery`/`ShengPlatformPower` → Wi‑Fi（`Ath12kWifi`+WCN7850 表）→ 蓝牙（`QcaBluetooth`）→ 音频（`PaganiAdsp`+`PaganiAudio` silent → AudioReach）。
4. **完整体验**：基带（MPSS/QMI/IPA）、相机（ISP + Torch）、视频、传感器、触觉、NFC/红外。

## 当前就可以做的离线准备

- 把 K90 的 DTS 与 `sm8750.dtsi` / Pagani DTS 对照，先补齐 `ufs@1d84000`、`mdss_mdp@ae00000`、DSI/panel、`apps_smmu@15000000`、`gpu_smmu@3da0000`、`rpmh`/`cmd-db`、`smem@81d00000`、`pcie@1c00000`、`usb` 节点的最小属性（节点先保持 disabled，等对应组件选中再开）。
- 在设备仓或 fork 的驱动器库中建立 `AnnibaleDrivers`：拷贝 Pagani 的 `NativeUfs`、`NativeMobileDisplay`、`NativeMobileDisplay` 依赖的 `Adreno830`/`PaganiPanel`/`PaganiInput` 骨架，替换板级参数文件；先保证能编译、能通过组件契约，再上机。
- 为 `GopFramebuffer` 准备 K90 的 GOP 参数（fb 0xfc800000，1156×2510，stride 4624，32bpp），并确认 `splash_region` 映射与 DarwinBoot 的 `VideoBase` 一致。
- 把 HackiOS 的 `annibale_goodix.c`、`annibale_battery.c`、`annibale_ufshc.c`、`annibale_adreno8/*` 中的 K90 常量提取成一张“板级事实表”（寄存器基址、中断号、GPIO、RPMh 资源、SMMU SID、固件分区），供组件替换时逐项对照，减少直接搬代码产生的隐性依赖。

## 风险提示

- Pagani 的驱动按 iPadOS 17.7.11 验证，K90 是 iPadOS 27.0.1 (arm64e)。直接把 17 的 IOKit 子类/虚表/预链接结构拿过来可能遇到类布局和 ABI 问题；HackiOS 的 `docs/analysis/2026-10-26-ios26-27-kernel-abi.md` 和 `native-security-init`、`arm64e-threaded-starts` 等补丁要作为 27 适配参考。
- Pagani 的 Wi‑Fi/BT（`peach`/WCN7880，BT 走 QUP2 SE6）、电池（NFG8011B）、触摸（S3910）、面板（AA594_P_7）都是 OnePlus 13T 的硬件，不能按同 SoC 直接照抄；每个都要按 K90 的硬件表替换。
- K90 的 UEFI 已经初始化了显示面板并把 framebuffer 交给内核；在 K90 自己的 MDP/DSI 驱动没接管前，不要让 `NativeMobileDisplay` 重新初始化面板，否则可能把已亮的屏关掉。先用 `GopFramebuffer` 验证 CPU 通路，再让 `NativeMobileDisplay` 接管。
- 当前 annibale `board.toml` 没有 GPU、网络、音频、基带、相机、传感器等组件；这些改动一旦加入，会改变预链接根集合和 stub 策略，需要同步重跑预链接回归并更新 `policies/bringup-prelink-policy.json`。
