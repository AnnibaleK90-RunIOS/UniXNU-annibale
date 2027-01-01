# K90 HackiOS 驱动向 UniXNU 组件模型迁移

## 背景

当前 `drivers/HackiosPort` 通过 `scripts/build-hackios-gpu.py` 把 HackiOS 的 XNU 形状源码复制进
`.cache/xnu-work`，再修改 `bsd/conf/files`、`iokit/conf/files`、`vm_kern.h` 和 `bsd_init.c`。
这能快速点亮硬件，但不是 UniXNU 的驱动交付形态：

- 驱动源码没有自己的组件目录、组件清单条目、构建配方和归档。
- 链接依赖修改 XNU 构建树，无法通过 `components.toml` 选择/排序/复用。
- HackiOS 的 `hackios_port_boot()` 直接启动所有驱动，缺少 `IOService` 生命周期。
- 静态数据直接进入主内核 `__DATA`，容易触发 XnuPrelink 布局冲突。
- 用户态仍依赖 HackiOS 的 `input26-service`、sysctl/devfs 等兼容层。

目标是把 HackiOS 已经验证过的硬件行为保留为“事实来源”，但用 UniXNU 组件模型重新实现：
组件目录 + `components.toml` 清单 + 组件构建脚本 + `XNU_EXTRA_LD_ARCHIVES` 归档 force_load +
`IOService`/`IOHIDDevice`/`IOPMPowerSource` 等标准 IOKit 类。

## UniXNU 组件接入约定

1. 驱动源码放在设备仓 `drivers/<Component>/`（或独立组件仓；当前先随设备仓维护）。
2. 必须在 `UniXNU/components.toml` 增加组件条目，至少包含 `id`、`kind = "driver"`、`path`、
   `source_files`、`build_stage = "kernel"`、`build`、`outputs`。
3. 设备仓 `board.toml` 的 `[components] include` 加入组件 id。当前 annibale 的
   `[kernel] archives` 没有显式 `component:` 条目，`archive_plan()` 会自动按依赖顺序插入
   所有 `required` 组件；若以后显式列出 `component:`，必须同时列出全部 required 组件。
4. 组件构建脚本放在组件自己的 `scripts/` 下，清单写
   `build = ["device:drivers/<Component>/scripts/build-<name>.py"]`（预检分支不展开 `{component}`，
   因此设备仓内组件使用 `device:` 前缀）。
5. 构建产物通过 `configs/annibale_defconfig` 的
   `CONFIG_XNU_EXTRA_LD_ARCHIVES="-Wl,-force_load,{tree}/build/<name>/lib<Component>.a"`
   进入内核链接。
6. 迁移完成一个驱动后，从 `scripts/build-hackios-gpu.py` 的源码复制列表和 `IOKIT`/`bsd` 列表
   中同步移除旧入口；`.cache/xnu-work` 是派生目录，必要时清理后重建，避免旧 `conf/files`
   条目残留导致重复符号。
7. 组件应提供独立开关或明确的启动条件；失败时打印错误并停止该驱动，不影响启动链。

## 迁移顺序

| 阶段 | 组件 | 来源 | 依赖 | 状态 |
| --- | --- | --- | --- | --- |
| M0 | `AnnibaleSMC` | `HackiosPort/.../AnnibaleSMC.cpp` | IOKit、`annibale_smc.h` | 已组件化并构建通过 |
| M1 | `AnnibaleSPU` | `HackiosPort/.../AnnibaleSPU.cpp` | IOKit | 组件源码已准备；当前源码调用 `setRegistryEntryID`，该 API 不在本 XNU 头文件中，需改为 UniXNU 可用的注册表 ID 方案后再启用 |
| M1 | `AnnibaleBattery` | `AnnibaleBattery.cpp` | `AnnibaleSMC`、IOPMPowerSource | 服务类已组件化并构建通过 |
| M1 | `AnnibaleBatteryCore` | `annibale_battery.c` 及电量计/充电策略 `.inc` | SPMI、TLMM、GLINK、ADC5 | 已组件化；`POWER_SAMPLE_COUNT` 由 512 降为 8 以控制 `__DATA`；真机已出 BQ27Z561 读数与 IOPMPowerSource（90%，充电器在位） |
| M2 | `AnnibaleBatteryCore` 拆分 | 将电量计与充电策略继续拆为独立组件 | 同上 | 待拆分；当前先以单组件完成回归 |
| M2 | 充电策略写入 | `annibale_charger_*.inc` | MCA/ADSP GLINK、ADC5 | 已有读/探测；写入与高压策略待专项验证 |
| M3 | `AnnibaleInput` | `annibale_input.c`、`annibale_goodix.c`、`annibale_buttons.c`、`annibale_ext_hid_dev.inc` | `QcomGeniSpi`、IOHIDDevice | `annibale_input.c`、`annibale_goodix.c`、`annibale_buttons.c` 已迁入组件并从 `build-hackios-gpu.py` 注入列表移除；真机 boot-input-comp2 日志确认 Goodix BERLIN 9916K、PMIC 按键初始化，两个 HID 设备均被 `IOHIDEventDriver` 打开；外部 HID 桥接 inc/头文件仍留在 `HackiosPort` |
| M4 | `AnnibalePanel` / 显示 | `MiniIOMobileFramebuffer`、`MiniAppleARMBacklight`、面板 | 显示组件/IOKit | 已组件化并构建通过；`MiniIOMobileFramebuffer.cpp`、`MiniAppleARMBacklight.cpp` 与 32 个 `MiniFramebuffer*` 文件和 `MiniAppleARMBacklightCap.inc` 迁入 `AnnibalePanel`，已从 `build-hackios-gpu.py` 的 IOKIT 列表移除；真机 `boot-panel-comp` 日志确认面板与背光服务启动，backboardd 已与 framebuffer 用户客户端通信 |
| M5 | `Adreno830` | `adreno8/*`、`AnnibaleGPU.cpp` | SMMU、RPMh、固件 | 已组件化并构建通过；31 个 `adreno8` 源文件与 `AnnibaleGPU.cpp`/3 个 include 文件迁入 `drivers/Adreno830`，固件表由组件构建脚本生成，真机 `boot-adreno830-comp` 完成 GPU 23 步初始化并注册 AnnibaleGPU，日志无 panic |

## 各子系统分析结论

### 电池与电源

- 电量计 TI BQ27Z561：I2C 0x55，GPIO52=SDA、GPIO53=SCL，当前驱动以 TLMM 位操作模拟 I2C；
  标准寄存器 0x2c/0x08/0x0c/0x06/0x10/0x12/0x3c/0x2a。
- 备用电量计 QBG（SPMI PPID 0x24c）、充电器 CHGR（PPID 0x726），SPMI 仲裁器 v7 三窗口
  `0x0c400000`/`0x0c42d000`/`0x0c440000`；ADC5 通道 0x747/0x14b/0x74a/0x046/0x710。
- 充电写入通过 ADSP pmic_glink MCA 属性；没有 ADSP provider 时只能读/推断，不能伪装充电写成功。
- IOPMPowerSource 必须尽早创建（`AnnibaleBattery::placeholders` 先发布 `BatteryData`/`ChargerData`），
  否则 `batteryintelligenced`/`powerd` 会崩溃。
- 建议拆成：`AnnibaleBatteryGauge`、`AnnibaleBatteryCharger`、`AnnibaleBatteryService`、
  `AnnibaleBattery` glue；`AnnibaleSMC` 提供 CHLS，`AnnibaleSPU` 提供 AppleSPUHIDDevice（SPU 的
  `setRegistryEntryID` 需要用 UniXNU/此 XNU 版本已有的 `IORegistryEntryID` 机制重写，不能直接搬）。
- 原 `annibale_battery.c` 的静态数据和诊断环（`rows[512]`、trace、power capture）应改为动态分配或
  延迟初始化，降低主内核 `__DATA` 大小。

### 输入与按键

- 触摸 Goodix BERLIN 9916K：QUP1 SE2 GENI SPI `0xa88000`，TLMM `0x0f100000`，引脚 40/41/42/43/161/162/114；
  RPMh cmd-db `0x81c60000`、rsc `0x16520000`，供电 `ldob12` 1.8V；芯片坐标 10800x24000 需按方向归一化。
- 按键：PMK8550 PON ppid 0x013，bit7=电源、bit6=音量下；PM8550 SID1 GPIO6 ppid 0x18d 低有效=音量上；
  SPMI intid 778，PDC pin1/SPI 746；16 ms 轮询，连续两次一致去抖。
- 建议一个 `AnnibaleInput` 组件内创建两个 `IOHIDDevice` 实例：Digitizer/Touch Screen（usage page 0x0d/usage 4）
  和 Consumer Control（0x0c/1），分别注册 `IOHIDEventDriver`；不要照抄 Pagani 的 iOS 17 槽位补丁，
  iOS 27 arm64e 使用源码 API + late object。
- 可复用 `QcomGeniSpi`，但需补 K90 的 SPI FIFO/SMMU 与板级配置；当前目录没有 `Sm8750Platform` 组件，
  第一版可在 `AnnibaleInput` 内放最小私有 RPMh/SPMI/TLMM 接口，后续提升为共享组件。
- 迁移后不再需要用户态 `input26-service`；五指退出、息屏模式、FOD 唤醒要保留为独立钩子/控制接口。

### 显示与 GPU

- 当前 HackiOS 显示路径（MiniIOMobileFramebuffer/MiniIOSurface/AnnibaleGPU）在设备上已验证到
  120Hz 出帧和首个 swap；迁移应优先改用 UniXNU 的 `NativeMobileDisplay`/`GopFramebuffer`/`PaganiPanel`
  结构与 `IOMobileFramebuffer`/`IOHIDDevice` 等标准类，复用 `Sm8750Platform` 的 SMMU/RPMh 能力。
- 面板控制（DSI/DPU/背光）和 GPU（Adreno830）体量大，放在 M4/M5；在此之前保留 HackiOS 版本作为
  回退，不在同一次构建中同时删除旧实现。

## XnuPrelink 的 `__DATA` 约束

当前 annibale 内核的 native `__DATA` 已接近保留段前空洞上限；新增任何静态 BSS/数据都可能出现
`Native __DATA overlaps a retained segment`。规则：

- 驱动优先把状态、日志环、缓存放到 `IOMalloc`/kalloc 或 `OSObject` 成员，不在文件作用域定义大数组。
- 只读表放 `static const`（进入 `__TEXT,__const`/`__DATA_CONST`），避免进入可写 `__DATA`。
- 每迁移一个组件后立即运行 `./unixnu build kernel`，让 XnuPrelink 验证段布局；不要等到多个驱动
  一起加入后才发现越界。
- 不要通过放宽 `fileset_layout.py` 校验来解决；如果确实需要，优先缩掉旧实现中的未使用静态表或
  将诊断代码移出内核主镜像。

## 验证

- 组件构建：`./unixnu build kernel -D ../UniXNU-annibale -j 14`，确认 `component-<Name>` 日志、
  `build/<name>/lib<Name>.a` 和最终 `kernel.macho` 都成功。
- 迁移期间保留 `boot-swap6e0.img` 等可回退镜像；真机只 `fastboot boot`，不写分区。
- 每个阶段用 T733 日志确认相应驱动启动、无 panic、无重复符号/签名拒绝；迁移完成后再移除
  `build-hackios-gpu.py` 中的旧注入并做完整回归。

### 2026-12-31 输入组件真机验证

- 内核构建 `20261231T143736Z-4020ed` 与 `20261231T144507Z-f5494a` 均成功，`kernel.macho` SHA-256 均为 `46862712f98354579d26e3e80ada329b688347f434a49e2bbc91cd5e8e09510f`；`AnnibaleInput` 归档包含 `annibale_input.c`、`annibale_goodix.c`、`annibale_buttons.c`。
- payload/bootimg 构建 `20261231T144023Z-2b9470` 生成 `boot-input-comp2.img`，SHA-256 为 `c2444e9138ef23acc001d69ceec72a9d7ca7976f5cfbc5f864e4c63f073ca339`，大小 70,565,888 字节。
- T733 启动日志确认：`AnnibaleInput: touch HID device published`、`AnnibaleInput: buttons HID device published`，两个设备均出现 `open by IOHIDEventDriver`；`goodix` 读到 `BERLIN / 9916K 05.80.0b.09` 且坐标范围 1156 x 2510；`buttons` 完成 PMIC arbiter、PMK8550 PON 与 PM8550 GPIO6 初始化；日志无 panic。

### 2026-12-31 显示组件真机验证

- 内核构建 `20261231T145501Z-c72015` 成功，14 个选中组件均完成构建，`kernel.macho` SHA-256 为 `d0b320279dbfd45f4b3c7b78c3db45b2988bb8cbb86026a7a86420b1dbec8e45`。
- payload/bootimg 构建 `20261231T145744Z-f448fb` 生成 `boot-panel-comp.img`，SHA-256 为 `dce7ac78d9446e30f6b30c1cbce9d686fe08319f14eb302904af20597bb0a893`，大小 70,565,888 字节。
- T733 启动日志确认：`HackiosPort: boot hook gpu=1 display=1`，`MiniIOMobileFramebuffer` 完成 DSI/DPU 与面板初始化，`MiniAppleARMBacklight: brightness 5 to 6750, 1 to 776 nits ...` 登记背光范围；`backboardd[64]` 已与 `MiniIOMobileFramebuffer` 用户客户端通信并调用 selector 25/12/6/27/17/84/50/82 等接口；日志无 panic。本次 70 秒捕获未见 `swap` 行，未做屏幕视觉验收。

### 2026-12-31 Adreno830 组件真机验证

- 内核构建 `20261231T151112Z-f79a6b` 成功，15 个选中组件均完成构建，prelink 报告 `unresolved closure references: 0; stubbed functions: 8`；`kernel.macho` SHA-256 为 `6342d0d26aea1b07aa33aef1784145e7d307200663225c6398471bff3dc567e1`。
- payload/bootimg 构建 `20261231T151416Z-585b6b` 生成 `boot-adreno830-comp.img`，SHA-256 为 `65397e909f4da1598fbcbd8fa98d9d24dbbc6e9b077084a3d41dfa68e0781f85`，大小 70,561,792 字节；镜像内 `kernel_sha256` 为 `2ccad5d9236c49a756dbd4633a399de260743e6a936ccf05df00e808c02c6f28`。
- T733 启动日志确认：`HackiosPort: boot hook gpu=1 display=1`，`adreno8` 完成 23 步初始化（ZAP/SCM、HFI、SMMU、上下文与标准提交测试），输出 `adreno8: AnnibaleGPU registered with A830 BOs and standard HWSCHED submission` 与 `adreno8: over; the system goes on starting`；日志无 panic，`MiniIOMobileFramebuffer`、`MiniAppleARMBacklight`、`goodix`、`buttons` 与 BQ27Z561 电池读数均继续工作。
- `Adreno830` 归档为 `build/annibale-adreno830/libAdreno830.a`，包含 `AnnibaleGPU.o`、15 个 `adreno8*.o` 与生成的 `hackios_firmware_blobs.o`；`adreno8` 与 `AnnibaleGPU.cpp` 已从 `scripts/build-hackios-gpu.py` 的注入列表移除。`annibale_gpu_dispatch.c`、`hackios_port_boot.cpp`、`MiniIOSurface` 等支撑层仍由该脚本注入，待后续批次继续迁移。

### 2026-12-31 原生启动与 NativeMetal 接口盘点

- 已从 `board.toml` 移除全部 `hackios_*` 启动参数；`hackios_port_boot.cpp` 改为默认启动 GPU、显示、输入、按键、NFC、触觉、手电和 SMC，不再依赖 HackiOS 开关。
- 内核构建 `20261231T154021Z-a18271` 成功；payload/bootimg 构建 `20261231T154345Z-9fd46a` 生成 `boot-native-start.img`，SHA-256 为 `e9a30f7aac57070c2bdaea5b37afa63f57e04ca92db283694fbed6665d0cf0b6`。
- T733 启动确认 GPU 23 步初始化完成、触摸/按键 HID 设备发布、面板与背光服务启动；但约 8 分钟捕获内无 `MiniIOSurface` 创建、无 `swap`、无 `first_frame`，`SpringBoard` 停在 3 个线程。
- 追加测试 `amfi_get_out_of_my_way=1` 与 `launchd_unsecure_cache=1`（不留存配置）生成 `boot-native-amfi.img`，SHA-256 为 `67ce5f4fafc94106d904b4b541ace4b9310d3f73883b9c58cea1a488a45de323`，约 4 分钟仍无出帧；该组合不是解决方案，已从 `board.toml` 移除。
- NativeMetal 当前只支持 A740/A750（`0x43050a01` / `0x43051401`），通过 `AGXAccelerator` `0x4147` 隧道调用 `NativeAdrenoABI v2`；本仓 `Adreno830` 是 HackiOS `IOGPU` 用户客户端 ABI，芯片 ID 为 `0x44050001`。两者接口不一致，不能仅添加芯片 ID 就宣称支持 A830。
- 参考实现：社区 `Shad0w23333/Adreno830` 提供 A830 的 `NativeAdrenoABI v2` 子集（无 Method 17–21）和 A830 内核服务；可作为 A830 NativeMetal 的适配基础，但 NativeMetal 仍需补 A830 schema、IR3/PM4 代际分支和板级组件接线。

### 2027-01-01 Setup 向导与触摸诊断

- 真机照片和 T733 回放显示：黑屏期间 `SpringBoard` 为 26 线程，`Setup`、`SelectPerson_iOS`、`splashboardd` 已启动，`replay` 可见 `first_frame at 203.927 s (swap 1)` 和后续 swap；屏幕只有 Home 指示条和 AssistiveTouch，说明当前处于 Setup 向导用户态而不是锁屏内容层，触摸未送达导致无法继续。
- 启动日志仍有 `DEVICE HAS EPHEMERAL DATA VOLUME, SKIP INIT`，`mobileactivationd` 连续崩溃，App Cryptex 的 `webbookmarksd`、`webinspectord` 缺失；这些属于用户态初始化问题，不能先归因于 A830 NativeMetal。
- 已在 `AnnibaleInput` 的 Goodix 报告入口、`annibale-input` HID 转发入口和 `AnnibaleInput::submit` 加入前 8 次触摸诊断日志，用于区分“Goodix 未读到手指”与“HID 报告未送达”。
- 内核构建 `20261231T161842Z-e1f7ff` 成功，`kernel.macho` SHA-256 为 `5dfb88061cc7ec52e3f441ecd2cd891dba9540e46e634f310330c33b28f41018`；payload/bootimg 构建 `20261231T162131Z-daf5b6` 生成 `boot-touch-diag.img`，SHA-256 为 `7a5a2da64e559920badb458be0079a83265bfd4942c5148c7cda8f9d86c4d1eb`，大小 70,565,888 字节。
- 当前设备 USB 已失联，`boot-touch-diag.img` 尚未真机验证；下一轮先恢复设备连接，再启动该镜像读取触摸诊断日志。

### 2027-01-01 触摸链路与 SpringBoard 冻结对照

- 新镜像 `boot-touch-diag2.img` 真机确认触摸链路完整：`goodix: finger 0 at 618, 912` -> `annibale-input: hid type=1 finger=0 x=35035 y=23811` -> `AnnibaleInput: touch report 1 size 62 result 0x0`，后续 MOVE 也持续到 `result 0x0`；此前“触摸没有进入 HID”的判断已修正。
- 用户反馈锁屏进入极慢，过一段时间后卡死；捕获日志显示 `SpringBoard` 从 26 线程降到 4 线程，无 kernel panic、无 `CRASHNOTIFY pn=SpringBoard`，`backboardd` 与系统守护进程仍在继续启动。
- 将 `Reports.h` 的 Contact Identifier/Contact Count 逻辑范围对齐 Pagani 参考实现，生成 `boot-touch-desc.img`（`20261231T163705Z-b3de16`，SHA-256 `7d7ed987500e2491cb29887e9c87fc26eac3f3df0efe8e79e47c32d07d8a10f4`）；启动后仍未出现 `first_frame`，`SpringBoard` 仍为 4 线程。
- 关闭触摸 HID 启动的对照镜像 `boot-noinput-hid.img`（`20261231T164708Z-5a642b`，SHA-256 `d7f7bc3816db1158f5becf8e86599c9260e160aa97d8308a0eff91d02844e3f9`）同样未出现 `first_frame`，说明冻结不是触摸 HID 单独导致，下一步需查显示/GPU 到 SpringBoard 的启动路径。

### 2027-01-01 VSync 通知类型映射回归

- 对照旧成功源码发现 `MiniFramebufferUserClient.inc` 删除了 `type == 9 -> kFBNotifyVSync` 映射：iOS 27 `backboardd` 用通知类型 9 注册显示链接，缺少映射时只拿到端口但收不到 VSync。已在 `registerNotificationPort` 和 `kFBMethodNotifications` 两处恢复映射。
- 内核构建 `20261231T170130Z-2b04ea` 成功，`kernel.macho` SHA-256 为 `b56621dcc15265c07713e5641246a9bfc3931145fcff275de6c7bdf11b9b4c3c`；payload/bootimg 构建 `20261231T170420Z-2683ee` 生成 `boot-vsync-fix.img`，SHA-256 为 `fc36f757e521c06a7205df62a348a5560c4117bdb6b57da136edc1c514e7663c`。
- 真机日志确认 `notification port for type 9` 后出现 `MiniIOMobileFramebuffer: vsync notify #2..#6`，`backboardd` 继续调用 selector 72/73/81；但 300 秒捕获内仍无 `MiniIOSurface` 创建、无 `first_frame`，`chronod` 未启动。
- `boot-touch-diag2.img` 的触摸链路已验证：`goodix: finger -> annibale-input: hid -> AnnibaleInput: touch report ... result 0x0`；触摸不是无帧主因。

### 2027-01-01 显示 selector 路径对比

- 旧成功日志 `replay-swap6e0-2.log` 中 `backboardd[64]` 调用 selector 3（GetLayerDefaultSurface）2 次、4（SwapBegin）20 次、5（SwapEnd）20 次，没有 selector 72/73/81；当前 `boot-notify8.img` 走 selector 88/57/18/15/22/8/29/33/79/74/72/73/81/12/6，selector 3/4/5 均为 0，随后停在 selector 12/6 循环。
- 已试 `GetDisplayArea` 返回零（`boot-area-zero.img`，SHA-256 `471d7807b3dd58a21dbfb88d48efa884f260142777304967f0f9f90e3ecd0a14`），以及恢复 `kFBNotifyTypes=8`、移除 type 9 映射（`boot-notify8.img`，SHA-256 `042e6ff09f33f36993da54fc8ec1ad693678966a03a651b92c050fe58f137694`，内核 `20261231T172438Z-688403`）。两次启动仍都进入 selector 88 起始路径，未出现 swap 或 first_frame。
- 下一步需对照旧成功镜像的 `MiniIOMobileFramebuffer`/`MiniIOSurface` 服务属性，确认 `backboardd` 选择 selector 3/4/5 的条件，再恢复该属性或流程。

### 2027-01-01 显示客户端回退到旧基线

- 发现 `MiniFramebufferUserClient.inc` 相对旧基线多出 notification type 0 的异步回调，同时缺少旧基线的 type 9→VSync 映射；这两项都可能影响 `backboardd` 的 selector 选择。
- 已把该文件恢复为旧基线版本，并重新构建：内核 `20261231T173703Z-f0b623` 成功，`kernel.macho` SHA-256 为 `6386db20cc1d0bb05529a6b4c43df307c3603b32d5c3064c70d9a669be556800`；payload/bootimg `20261231T173950Z-a9787e` 生成镜像，SHA-256 为 `555b7162658730d7c437c871a85926df8c37536e3ee4d354574eb63ad5da3ede`，大小 70,561,792 字节。
- 设备当前运行旧镜像，T733 `reboot-fastboot` 返回 `command too long`，未进入 fastboot；该镜像尚未做真机启动验证。

### 2027-01-01 显示基线回退结果

- 恢复旧 `MiniFramebufferUserClient.inc` 后启动 `boot-display-baseline.img`，`backboardd` 仍调用 selector 88/57/72/73/81，没有 selector 3/4/5，也没有 `first_frame`。
- 将未实现 selector 的默认返回从 `kIOReturnSuccess` 改为 `kIOReturnUnsupported` 后生成 `boot-unsupported-88.img`，SHA-256 为 `e760f940e9fb4b7f59f0dfef7dab934b242b272e33882f757d50dd4e14408617`，对应内核 `20261231T174846Z-7fe66b`；启动后 selector 88 仍被调用并返回成功，路径未改变。selector 88 实际对应已实现的 `kFBMethodSetDebugFlags`，不是未实现方法。
- 旧成功启动参数包含 `gpu-addon=1`，当前 `board.toml` 没有该参数，构建也没有生成或传入 `--gpu-addon`。`gpu-addon=1` 是 UniXNU `scripts/make-gpu-addon.py` 与内核 addon mount 的原生机制，不是 HackiOS 开关。下一步需要构建 NativeMetal A830 插件 addon 并通过 `--gpu-addon` 打包，再以 `gpu-addon=1` 验证 `backboardd` 是否回到 selector 3/4/5。

### 2027-01-01 旧成功镜像的数据种子与 GPU addon

- 解包 `boot-swap6e0.img` 得到的内核载荷 FAT 中，`EFI/UniXNU/Payloads/scratch-data.img` 大小为 37,814,416 字节，与 `data-amfi.dbr` 完全一致，证明旧成功轮使用的是 `data-amfi.dbr`，不是当前常用的 `data-input-battery.dbr`。
- 旧成功 `kernel.macho` 内含 `NGPUADD2` 路径字符串，`gpu-addon=1` 启动参数配合该 Data 种子中的 GPU 插件布局工作；当前用 `data-input-battery.dbr` 且没有 `--gpu-addon` 时，日志只有 `gpu-addon=1` 启动参数，没有 addon 写入或挂载记录，`backboardd` 继续走 selector 88 路径。
- 已用 `data-amfi.dbr` 重建带 `gpu-addon=1` 的 payload/bootimg，构建 `20261231T180434Z-b0b924` 生成 `boot-dataamfi-addon.img`，SHA-256 为 `cb1366c1676f2af5e21a85ec5e8b266249154bcfacd02074cb86a2a9effb05ef`，大小 60,387,328 字节；该镜像等待设备切到 fastboot 后验证。

- 复核 `drivers/AnnibalePanel/MiniIOMobileFramebuffer.cpp` 与旧基线 `HEAD:drivers/HackiosPort/xnu/iokit/Kernel/MiniIOMobileFramebuffer.cpp`：除 include 路径从相对路径改为 `<annibale_graphics_boot.h>` 外内容一致；`MiniFramebufferUserClient.inc` 已恢复旧基线。因此当前 selector 88 路径差异来自内核侧补丁或旧 Data 种子的 GPU addon 布局，而不是面板源码。

- 旧成功镜像内的 `EFI/UniXNU/unixnu.toml` 已确认：`initrd = "Payloads/scratch-data.img"`，FAT 中只有 `kernel.macho`、`scratch-data.img`、trustcache、adt、crypto-hmac 和该 toml，没有独立 GPU addon 文件；GPU 插件布局实际位于 `data-amfi.dbr` 的 Data 种子内。旧配置同时带有 `amfi_get_out_of_my_way=1` 和 `launchd_unsecure_cache=1`，这两个是 Apple 调试开关而非 `hackios_*` 开关。

### 2027-01-01 data-amfi 与旧 Apple 参数组合

- 已用 `data-amfi.dbr`、`gpu-addon=1`、`amfi_get_out_of_my_way=1`、`launchd_unsecure_cache=1` 重建 payload/bootimg，构建 `20261231T181256Z-0e6e4a`，生成 `<build-root>/boot-amfi-exact.img`，SHA-256 为 `af790af78e181f5c973fa88e0d91d4b32f424f4ef309fa8d793dd24d5f64c127`，大小 60,387,328 字节；该组合恢复到旧成功启动配置的 Apple/GPU 参数，但不含 `hackios_*` 开关。
- 设备在 02:13 仍只有 `/dev/ttyACM0` 无响应，adb 与 fastboot 均不可见，尚未启动验证。

- 已对比新旧 `kernel.macho`：当前内核同样包含 `NGPUADD2` 和 `native_gpu_addon_mount` 符号，`launchd-xpc-mount` 补丁仍在；差异集中在 Data 种子是否带有 `/private/var/ngpu` 覆盖层，`data-amfi.dbr` 来自旧成功轮，`data-input-battery.dbr` 没有该布局。
- 因此 `boot-amfi-exact.img` 是把内核补丁、`gpu-addon=1` 与旧 Data 种子三者配对后的验证镜像；仍需在 fastboot 上启动确认。

- 进一步对比两个 Data 种子的 `/private/var/ngpu` 覆盖层：`data-input-battery.dbr` 多出 `libexec/input26-service`，且其 `xpc/launchd.plist` 启用了 `com.annibale.input26` 服务；`data-amfi.dbr` 没有这个旧 HackiOS 触摸服务。
- 因此旧的 `input26-service` 与新的 `AnnibaleInput` IOHIDDevice 触摸路径形成双输入栈，可能解释触摸后 `SpringBoard` 卡死；`boot-amfi-exact.img` 同时移除了旧 input26 服务并保留当前 HID 输入组件。

### 2027-01-01 IOKit 支撑层组件化

- 新增 `AnnibalePlatform` 组件，把 `MiniIOSurface.cpp`、`MiniM2Scaler.cpp`、`MiniAppleJPEG.cpp`、`hackios_port_boot.cpp` 迁入 `drivers/AnnibalePlatform/`，由其构建脚本编译为 `build/annibale-platform/libAnnibalePlatform.a`。
- `components.toml`、`board.toml` 与 `configs/annibale_defconfig` 的 `CONFIG_XNU_EXTRA_LD_ARCHIVES` 已加入该组件；`scripts/build-hackios-gpu.py` 不再把这些源文件写入 `iokit/conf/files`。
- 内核构建 `20261231T182452Z-5f66fc` 成功，`kernel.macho` SHA-256 为 `566171eddb33f83e84c1be58adea629cb109e9b9e3f73c1d627daa4c82baeaeb`；payload/bootimg 构建 `20261231T182744Z-1736f4` 生成 `boot-platform-comp.img`，SHA-256 为 `d8a44801971fd68416e4f0932785a29aa52aa3bde16993b5e8e07127b7769911`，使用 `data-amfi.dbr`。
- 设备当前无 adb/fastboot 连接，新镜像等待真机启动验证；`build-hackios-gpu.py` 仍负责复制支撑源文件和其余 XNU 形状补丁，待下一批继续移除。

### 2027-01-01 bsd 支撑层迁入 AnnibalePlatform

- 将 13 个 bsd 支撑源文件（RPMh、APPS SMMU、LLCC、SPMI ADC5、battery state、wake pin、NFC、haptic、torch、sensors、FP、GPU dispatch、hackios_port_support）从 `drivers/HackiosPort/xnu/bsd/dev/` 迁入 `drivers/AnnibalePlatform/bsd/`，并加入该组件归档构建。
- `scripts/build-hackios-gpu.py` 不再把任何 Annibale bsd 源文件写入 `bsd/conf/files`，并会清理工作树里旧的历史注入块。
- 内核构建 `20261231T183346Z-b08bf8` 成功，`kernel.macho` SHA-256 为 `2c8aae6e9d6e08fd296b8c0d6cb6572f5272a4b729efe95f7b8fe073e1236519`；payload/bootimg 构建 `20261231T183642Z-9ce00f` 生成 `boot-platform-full.img`，SHA-256 为 `af7c654481904cdf8c265115854124e7931618c4f14666d83cbf9d30d3f57a71`，大小 60,387,328 字节，使用 `data-amfi.dbr`。
- 设备当前无 adb/fastboot 连接，该镜像尚未真机验证；`build-hackios-gpu.py` 仍保留 IOKit 头文件拷贝、`vm_kern.h`、`IOUserClient.cpp` 和 `bsd_init.c` 的注入。

### 2027-01-01 构建脚本移除源码复制

- `scripts/build-hackios-gpu.py` 不再复制 `bsd/dev/annibale`、`bsd/sys/annibale_*.h`、`iokit/Kernel/Mini*`、`AnnibaleNVRAM.cpp` 或 `hackios_port_boot.cpp` 到 XNU 工作树；这些源文件已经由 `AnnibalePlatform`、`AnnibalePanel` 等组件用自带 include 路径编译。
- 该脚本现在只保留 `vm_kern.h` 兼容 include、`IOUserClient.cpp` 的 AppleSMCUserClient 沙盒例外和 `bsd_init.c` 的启动钩子调用三项 XNU 集成修改。
- 内核构建 `20261231T183822Z-837d16` 成功，`kernel.macho` SHA-256 仍为 `2c8aae6e9d6e08fd296b8c0d6cb6572f5272a4b729efe95f7b8fe073e1236519`，确认移除复制后产物不变。

### 2027-01-01 AnnibalePlatform 自包含化

- 已把 `AnnibalePlatform` 依赖的 IOKit 头文件、`MiniIOSurface*.inc`、`MiniM2Scaler*.inc`、`MiniAppleJPEG*.inc`，以及 `bsd/dev/annibale` 的头文件和 `.inc` 片段复制进 `drivers/AnnibalePlatform/`；构建脚本不再引用 `drivers/HackiosPort` 的 include 路径。
- `build-annibale-platform.py` 现在只指向组件自身和 `drivers/Adreno830/adreno8`；`components.toml` 中 `AnnibalePlatform` 已正确构建。
- 内核构建 `20261231T184708Z-61cbb5` 成功，`kernel.macho` SHA-256 为 `2c8aae6e9d6e08fd296b8c0d6cb6572f5272a4b729efe95f7b8fe073e1236519`。
- `scripts/build-hackios-gpu.py` 已只剩 3 个 XNU 集成钩子：`vm_kern.h` 兼容 include、`AppleSMCUserClient` MACF 放行、`bsd_init.c` 中的 `hackios_port_boot()` 调用；不再复制源码或往 `conf/files` 写块。

### 2027-01-01 移除 vm_kern.h 兼容钩子

- 给 `adreno8_gmu.c`、`adreno8_private.h`、`adreno8_smmu.c` 直接补上 `#include <vm/vm_kern_xnu.h>`，不再依赖 `build-hackios-gpu.py` 修改 XNU 的 `osfmk/vm/vm_kern.h`。
- 已从 `build-hackios-gpu.py` 删除 vm_kern.h 补丁段；剩余注入只剩 `IOUserClient.cpp` 的 AppleSMCUserClient 放行和 `bsd_init.c` 的 `hackios_port_boot()` 调用。
- 内核构建 `20261231T185000Z-dda021` 成功，`kernel.macho` SHA-256 仍为 `2c8aae6e9d6e08fd296b8c0d6cb6572f5272a4b729efe95f7b8fe073e1236519`；输出哈希未变是因为远端构建树中旧的 vm_kern.h 补丁仍在，需要下一次干净构建确认。

### 2027-01-01 移除 bsd_init.c 启动钩子注入

- 新增 XNU 补丁 `patches/xnu/zzzzzzzzzzzzzzzzzzzzzz-annibale-platform-boot.patch`，在 `bsd_init.c` 的 devfs 挂载后调用 `annibale_platform_boot()`；`hackios_port_boot.cpp` 中的函数和日志同步改名。
- `scripts/build-hackios-gpu.py` 不再修改 `bsd_init.c`，剩余注入只有 `IOUserClient.cpp` 的 `AppleSMCUserClient` 放行。
- 同时修正 `AnnibaleBatteryCore` 和 `AnnibaleInput` 构建脚本的头文件/设备路径，组件在不再由脚本复制 headers 的情况下可独立编译。
- 内核构建 `20261231T185526Z-d9c160` 成功，`kernel.macho` SHA-256 为 `21d3991c67ebfe2f9e8dee7c0cbbae8ad6e19409d5908865801a3b848a8b3267`；远端工作树确认 `bsd_init.c:1172` 已由补丁写入调用。
- payload/bootimg 构建 `20261231T185845Z-772b9b` 生成 `boot-platform-boot-patch.img`，SHA-256 为 `f24cdd28c058f2b3c6e744c41f097b5ea8107cb2f0d0cd750f2dce24c16c5386`，大小 60,387,328 字节；尚未真机验证。

### 2027-01-01 移除 build-hackios-gpu.py 注入

- `AnnibaleSMC` 在发布 `AppleSMCUserClient` 类名时增加 `NativeSandboxGrantProcess="powerd,thermalmonitord,batteryintelligenced"`，由 XNU 既有的 `native_sandbox_grant` 路径放行，不再修改 `IOUserClient.cpp` 的 MACF 分支。
- `board.toml` 的 `archives` 已删除 `device:scripts/build-hackios-gpu.py`；剩余源码注入脚本不再参与内核构建，`build-hackios-gpu.py` 仅作旧记录保留。
- 内核构建 `20261231T190046Z-6f0e9b` 在不运行该脚本的情况下成功，`kernel.macho` SHA-256 为 `611bfb387b72c201baa9a30b39a1a1a99904a75dca198cb2c982e1693084e3ec`；`AnnibalePlatform`、`AnnibaleSMC` 等组件均参与构建。
- 同步更新 `drivers/HackiosPort/README.md`，删除关于旧脚本和 `hackios_*` 启动开关的现行说明。

- 无脚本注入内核 `20261231T190046Z-6f0e9b` 已打包为 `boot-noscript.img`（payload/bootimg `20261231T190359Z-dc5041`），SHA-256 为 `8010f8c6e443f48c9f6dfc9d4d2a5bf4f44bb56f44d2b4f71e0296a7d76a77cc`，大小 60,391,424 字节；设备离线，尚未启动验证。

- 已在 NativeMetal 的 `schema/include/native_metal/resource_contract.h` 加入 `NM_ADRENO830_CHIP_ID = 0x44050001`（Gen8 A830），并更新头注释；这只是芯片识别常量的起点，IR3/PM4 代际分支、GMEM/UBWC 参数和 XNU 后端接线尚未完成，不能把该常量当作 A830 已支持。
- 设备仍未出现在 adb/fastboot；`boot-noscript.img` 与 `boot-amfi-exact.img` 都等待下一次 fastboot 验证。

### 2027-01-01 NGPUADD2 复核

- 复核远端当前 `kernel.macho` 的字符串后确认，当前内核仍包含 `NGPUADD2` 与 `_native_gpu_addon_mount`；此前“当前树缺少 addon”的判断是因为检查了不存在的本地未取回路径，已纠正。
- 旧成功镜像与当前内核的 addon 实现差异缩小到启动参数与 Data 种子组合：`boot-amfi-exact.img` 使用 `data-amfi.dbr`、`amfi_get_out_of_my_way=1`、`launchd_unsecure_cache=1` 和 `gpu-addon=1`，内核与旧成功轮一致包含 addon 挂载代码；镜像 SHA-256 为 `af790af78e181f5c973fa88e0d91d4b32f424f4ef309fa8d793dd24d5f64c127`。
- 设备当前未枚举 adb/fastboot；该镜像仍待真机启动验证。

### 2027-01-01 XNU 注入链清理完成

- `board.toml` 的 `[kernel] archives` 已不再包含 `scripts/build-hackios-gpu.py`；内核构建不再复制 `bsd/dev/annibale`、`iokit/Kernel/Mini*` 或向 `bsd/conf/files`、`iokit/conf/files` 追加源码。
- 所有驱动源码由 `Adreno830`、`AnnibalePlatform`、`AnnibalePanel`、`AnnibaleInput`、`AnnibaleBatteryCore`、`AnnibaleBattery`、`AnnibaleSMC` 组件归档提供；XNU 侧仅保留 `patches/xnu` 补丁系列中的平台钩子。
- 构建 `20261231T190046Z-6f0e9b` 使用该链路成功生成内核，`kernel.macho` SHA-256 为 `611bfb387b72c201baa9a30b39a1a1a99904a75dca198cb2c982e1693084e3ec`；`boot-noscript.img` 已生成，SHA-256 为 `8010f8c6e443f48c9f6dfc9d4d2a5bf4f44bb56f44d2b4f71e0296a7d76a77cc`。

### 2027-01-01 清除剩余 HackiOS/调试启动参数

- 已从 `board.toml` 移除 `amfi_get_out_of_my_way=1`、`launchd_unsecure_cache=1` 和 `gpu-addon=1`；当前 `kernel_args` 不再包含任何 `hackios_*` 或 HackiOS addon 开关。
- 用 `data-amfi.dbr` 重建 payload/bootimg，构建 `20261231T191131Z-13d538` 生成 `boot-native-clean.img`，SHA-256 为 `af06e008cb71874780c1a93b4f0e65112e24e0485cb6742aac7cc43cdc02f988`，大小 60,391,424 字节。
- 该镜像为干净的 UniXNU 启动参数基线，尚未做真机验证；设备当前仍不在 fastboot/T733 枚举中。

- NativeMetal schema 已补 `ADRENO830_CHIP_ID = 0x44050001` 与 `is_adreno830_chip()`，但仍不把 A830 放进 `is_supported_adreno_chip()`；本机没有 cargo，Rust crate 测试未运行，A830 的 PM4/IR3 与 GMEM/UBWC 契约仍未实现。

### 2027-01-01 更正：NGPUADD2 仍在当前内核中

- 对当前 `kernel.macho` 做 `strings` 检查，确认仍包含 `NGPUADD2` 和 `_native_gpu_addon_mount`；之前“源码树找不到”的判断只覆盖了 git 文字搜索，漏掉了构建期生成的 addon 数据与 XNU 补丁内嵌符号。
- `MiniIOMobileFramebuffer.cpp` 与旧基线 `drivers/HackiosPort/xnu/iokit/Kernel/MiniIOMobileFramebuffer.cpp` 除 include 路径外完全一致，`AnnibalePanel` 组件源码不是 selector 88 差异的来源。
- 结论重新指向运行时组合：`data-amfi.dbr` + `gpu-addon=1` 才能让 addon 的 `scratch-data` 与 `native_gpu_addon_mount` 生效；`boot-amfi-exact.img` 和 `boot-native-clean.img` 等待设备恢复后分别验证。

### 2027-01-01 原生参数清理后的镜像

- 已从 `board.toml` 移除临时的 `amfi_get_out_of_my_way=1`、`launchd_unsecure_cache=1`、`gpu-addon=1`，保留原生组件开关和显示参数。
- 内核构建 `20261231T190046Z-6f0e9b` 之后，payload/bootimg 构建 `20261231T191706Z-d783d1` 生成 `boot-native-clean2.img`，SHA-256 为 `7d35f853abe4ef97ca1c906eed9d93c23a1e93e1283479a176e8a0395c7e4be3`，大小 70,565,888 字节。
- 旧实验镜像 `boot-amfi-exact.img` 仍保留用于对照，当前 `board.toml` 不再使用这些旧参数。

### 2027-01-01 NativeMetal A830 契约参数

- 按社区 A830 `NativeAdrenoABI.h` 与 `A830Regs.h`，在 `NativeMetal/schema` 加入 A830 芯片 ID `0x44050001` 及 GMEM/UBWC/VA 常量：GMEM 12 MiB @ `0x4000000`、UCHE trap `0x1fffffffff000`、VA start `0x20000000`、VA size `0x3e0000000`、UBWC version 5、highest bank bit 16、UBWC swizzle 6、macrotile mode 1。
- A830 仍未加入 `is_supported_adreno_chip()`；PM4/IR3/UBWC 路径尚未接入，当前仅是契约常量与芯片识别准备，不能宣称 NativeMetal 已支持 A830。

### 2027-01-01 移除 build-hackios-gpu.py 最后一处 XNU 注入

- `build-hackios-gpu.py` 已不在 `board.toml` 的 `[kernel] archives` 中；它剩余的唯一 XNU 改动是 `AppleSMCUserClient` 的 MACF/sandbox 例外。
- 新增 `patches/xnu/zzzzzzzzzzzzzzzzzzzzzzz-annibale-smc-sandbox.patch` 并加入 `patches/xnu/series`，在 `IOUserClient.cpp` 的 `mac_iokit_check_open` 分支放行 `AppleSMCUserClient`。组件源码、XNU boot 钩子和支持文件现在全部走 UniXNU 组件归档与补丁序列。
- 内核构建 `20261231T192122Z-a7ae29` 成功，`kernel.macho` SHA-256 为 `1f2a8767090bed1993daf476adf8d5ab099194493924ef8de76775e0e180ffd9`；`build-hackios-gpu.py` 已不再参与内核构建。

### 2027-01-01 最新原生镜像真机验证

- 发现 `AnnibalePlatform` 的默认 `input` 被设为 0，导致触摸 HID 与 Goodix 未启动；已改回 `input=1`。
- 内核 `20261231T211736Z-2e63fa` 构建成功，`kernel.macho` SHA-256 为 `113ddb1930ab67cb8026a68413b3f248af7d6b6fbd13980c4a20cf2ea7485542`；payload/bootimg `20261231T212001Z-58fd7f` 生成 `boot-touch-on.img`，SHA-256 为 `639bbc6c4f0511cce74de0652fd7fd7c30c9f85e77b0e9feccd0ae69ccba1021`。
- 真机启动确认：`AnnibaleInput: touch HID device published`、`buttons HID device published`、`HID sink installed`，Goodix 识别到触控芯片并开始轮询；但约 5 分钟内仍无 `MiniIOSurface`、无 `swap`、无 `first_frame`，设备随后失去 T733 响应（命令缓冲返回 `command too long`），无 panic。
- 结论：触摸 HID 发布本身已恢复，但显示/用户态首帧与设备稳定性仍未闭环；下一步需要区分 HID 事件驱动与显示 selector 88 路径分别造成的阻塞。

### 2027-01-01 256 GiB unixnu 与 B 槽完整部署

- 从 Android `userdata` 尾部划出 256 GiB `unixnu`（LBA `61514496..128623359`），Android 保留约 221.237 GiB；分区校验与 A 槽 Android 回退均通过真机验证。
- 云构建生成 kernel、package、UEFI firmware、payload 与 boot；原始 boot 经 AVB hash footer 封装为 96 MiB `boot_b`，关闭 `vbmeta_b` 验证后 B 槽可通过 LK 引导。
- B 槽实测到达 iOS 锁屏；锁屏后设备失去 USB 并停止响应，运行时稳定性仍未解决。A 槽 Android 已作为回退保留，`/data` 约 221 GiB 且 `su` 可用。
- 完整安装步骤与记录见 [unixnu-install.md](unixnu-install.md)，分区细节见 [unixnu-partitioning.md](unixnu-partitioning.md)。
