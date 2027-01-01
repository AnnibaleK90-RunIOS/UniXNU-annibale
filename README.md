# UniXNU-annibale

REDMI K90（`annibale`，SM8750 / 骁龙 8 至尊版，Adreno 830）的 [UniXNU](https://github.com/UniXNU/UniXNU) 设备端口仓库。

> **状态：A 槽 Android 与 B 槽 UniXNU 已完成 256 GiB `unixnu` 分区上的全新部署。B 槽通过封装后的 96 MiB `boot_b` 引导到 iOS 锁屏；锁屏后设备失去 USB 并停止响应，运行时稳定性仍未解决。A 槽 Android 保留为回退，`/data` 约 221 GiB 且 `su` 可用。**

## 目标

- 设备：REDMI K90，代号 `annibale`，SoC SM8750，Adreno 830。
- 默认 OS profile：`ios-27.2.1-24B156`（iPhone18,2 / V54AP，iPhone 17 Pro Max 身份，iOS 27.2.1）。profile 随仓库放在 `os-profiles/ios-27.2.1-24B156/`，UniXNU 会从设备仓解析。
- CPU 页表：**4 KiB**（`board.toml` 的 `[arch] page_size = 4096`，`configs/annibale_defconfig` 设 `CONFIG_XNU_ARM64_16K_PAGES=n` + `CONFIG_XNU_NATIVE_CS_HASH_CACHE=y`）。K90 的 EL2/hypervisor 不允许 EL1 使用 16 KiB stage-1 页表；同机型可用的 HackiOS 内核也是 4K。
- 引导：沿用 K90 现有槽位布局，UEFI + UniXNU `DarwinBoot` 放在 `boot_b`（96 MiB 上限），Android 保留在另一槽位。
- GPU 路线：UniXNU 主线是 NativeMetal；A830 的当前可行路线是 `Adreno830` + `AdrenoMetal`（Turnip），详见 [docs/driver-port-map.md](docs/driver-port-map.md)。
- 不包含任何 Apple 固件或厂商固件；固件由使用者在本地从自有设备与官方 IPSW 提取。

## 当前进度

- **已完成部署**：从 Android `userdata` 尾部划出 256 GiB `unixnu` 分区，Android 剩余 `userdata` 约 221.237 GiB；内核、payload、UEFI、根镜像与 B 槽引导镜像均已生成。
- **B 槽可启动**：`boot_b` 使用 96 MiB 封装镜像并通过 K90 ABL 的 OS version/AVB 检查；B 槽启动到 iOS 锁屏，Android A 槽仍能正常启动和提供 root。
- **驱动进展**：AnnibalePlatform、AnnibaleSMC、Adreno830、AnnibalePanel、AnnibaleInput、AnnibaleBattery/BatteryCore 已纳入内核与组件目录；NativeMetal 资源契约补入 A830 常量。
- **当前阻塞**：锁屏后设备失去 USB 并停止响应；Data seed 仍为 2 GiB 开发种子，扩容到 256 GiB 需要 macOS；网络与音频尚未在 UniXNU 下验证。
- **验证记录**：完整步骤与哈希见 [docs/unixnu-install.md](docs/unixnu-install.md)，分区流程见 [docs/unixnu-partitioning.md](docs/unixnu-partitioning.md)，组件布局见 [porting.toml](porting.toml)。

## 下一步

1. 采集 B 槽锁屏后失联时的 UEFI/kernel crash ring 与日志，区分显示、GPU 与电源路径。
2. 修复锁屏稳定性后，再验证触摸、输入、网络、音频与长期运行。
3. 有 macOS 主机时用 `seed-data-grow.py` 扩大 Data 种子，使其使用 `unixnu` 剩余空间。

## 文件说明

| 路径 | 作用 |
| --- | --- |
| `board.toml` | format 2 板级配置：板名、SoC 源、iOS 27.2.1 profile、组件选择、payload 与启动镜像限制 |
| `os-profiles/ios-27.2.1-24B156/` | iOS 27.2.1 iPhone18,2 profile、`configs/ios.config` 与 XNU 补丁序列 |
| `feeds.toml` | 共享 SM8750 SoC 仓固定提交（`IssacL04/UniXNU-sm8750-common`） |
| `porting.toml` | 端口记录：13 个区域的输入、配置、完成条件与当前缺口 |
| `configs/annibale_defconfig` | 4K CPU + 4K GPU SMMU 的默认配置 |
| `dts/annibale.dts` | 板级设备树骨架，包含 `sm8750.dtsi`，内存与 CPU 节点已能编译 |
| `patches/xnu/series` | 板级 XNU 补丁列表（SMP、PGO/link stubs、kernel stack shift） |
| `proprietary-files.txt` | 固件输入清单，待从 K90 原厂固件填充哈希 |
| `scripts/package.sh` | UniXNU 通用打包脚本（已把 `--os 27` 指向 iOS 27.2.1、默认 4K） |
| `scripts/unixnu-partition.py` | K90 动态分区工具：从 Android `userdata` 尾部创建可设大小的 `unixnu` 分区 |
| `docs/unixnu-partitioning.md` | 动态分区的检查、规划、应用与失败处理说明 |
| `docs/driver-port-map.md` | HackiOS K90 驱动与 UniXNU SM8750 组件的逐项移植对照 |
| `package/` | 板级打包资源目录，当前为空 |

## 构建流程

完整安装、云构建、根镜像、boot_b 封装和刷写步骤见 [docs/unixnu-install.md](docs/unixnu-install.md)。核心命令如下（在一个包含 UniXNU 主仓、本设备仓和 UEFI 仓的目录里）：

```sh
cd UniXNU
./unixnu defconfig annibale_defconfig -D ../UniXNU-annibale
./unixnu fetch -D ../UniXNU-annibale
./unixnu status --json -D ../UniXNU-annibale
./unixnu build kernel -D ../UniXNU-annibale
./unixnu build package -D ../UniXNU-annibale
./unixnu build firmware -D ../UniXNU-annibale --uefi ../uefi-annibale
./unixnu build payload -D ../UniXNU-annibale --uefi ../uefi-annibale \
  --data-ramdisk $HOME/k90-builds/data-amfi.dbr \
  --unique-chip-id 00000001
./unixnu bootimg -D ../UniXNU-annibale --uefi ../uefi-annibale \
  --dtb out/annibale/ios-27.2.1-24B156/annibale/device-tree/hardware.dtb
./unixnu build userdata -D ../UniXNU-annibale
```

`boot_b` 不能直接刷原始 `boot.img`：需要先用 `avbtool add_hash_footer` 补成 96 MiB 并写入 AVB 页脚，且 `os_version` 必须非零；具体命令和哈希校验见完整部署文档。产物在 `out/annibale/ios-27.2.1-24B156/annibale/`。

## Linux 主机构建注意事项

- 工具链在 `/opt/unixnu-linux`，`scripts/linux/setup-toolchain.py` 负责初始化；还需要 CMake 3.26+ 与 `unifdef` 2.12+。
- clang 使用带四参数 `__ptrauth(..., "authenticates-null-values")` 的 24 版本补丁（来自 `dddqmmx/UniXNU-diting`，Apache-2.0 WITH LLVM-exception）。
- arm64e 内核需要 `-fptrauth-function-pointer-type-discrimination`（Linux LLVM 默认不启用，本仓库的 UniXNU fork 的 `scripts/unixnu/kernel.py` 已加）。
- `XnuPrelink` 使用带 24B156 审查映射的 fork 分支；当前分支只维护 iOS 27.2.1（24B156）目标。

## 下一步

1. 继续把当前 iOS 27.2.1 内核镜像跑过早期启动 panic，直到 `bsd_init` / launchd。
2. 按 `docs/driver-port-map.md` 接入 `GopFramebuffer`、`BootProgress`、`NativeUfs`、触摸/按键、USB；再处理显示面板、GPU、Wi-Fi/BT、音频、基带和相机。
3. 在获得并核对实测结果前，保持 `porting.toml` 中各区域为 `planned`，不要提前写成已验证。

## 参考

- [UniXNU 移植文档](https://unixnu.com/porting/)
- [UniXNU 设备仓库格式](https://unixnu.com/porting/device-repository)
- [UniXNU 组件目录](https://unixnu.com/reference/components)
- [UniXNU 迁移指南](https://unixnu.com/porting/migration)
- K90 HackiOS 工作区：[AnnibaleK90-RunIOS/hackios-redmi-k90-annibale](https://github.com/AnnibaleK90-RunIOS/hackios-redmi-k90-annibale)
- 同 SoC 参考端口：[UniXNU-Pagani_SM8750](https://github.com/Shad0w23333/UniXNU-Pagani_SM8750)、[UniXNU_dodge_SM8750](https://github.com/lihenggui/UniXNU_dodge_SM8750)

## 许可

本仓库以 BSD-2-Clause-Patent 发布，许可证全文见 `LICENSE`；模板与 `scripts/package.sh` 来自 UniXNU 项目，版权归其贡献者所有。
