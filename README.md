# UniXNU-annibale

REDMI K90（`annibale`，SM8750 / 骁龙 8 至尊版，Adreno 830）的 [UniXNU](https://github.com/UniXNU/UniXNU) 设备端口仓库。

> **状态：4K 内核镜像已能通过 EL1/MMU 进入 `arm_init`，正在处理早期启动 panic；尚未到 `bsd_init` / launchd，也没有用户态。** UEFI 菜单与 SPMI 按键、2 GiB DarwinBoot 窗口、panic 屏均已在真机验证。`payload.runtime.enabled = false`，还没有 Data 种子和信任缓存。真机只做 `fastboot boot`，不写分区，Android 双系统保留在另一槽位。

## 目标

- 设备：REDMI K90，代号 `annibale`，SoC SM8750，Adreno 830。
- 默认 OS profile：`ios-27.2.1-24B156`（iPhone18,2 / V54AP，iPhone 17 Pro Max 身份，iOS 27.2.1）。profile 随仓库放在 `os-profiles/ios-27.2.1-24B156/`，UniXNU 会从设备仓解析。
- CPU 页表：**4 KiB**（`board.toml` 的 `[arch] page_size = 4096`，`configs/annibale_defconfig` 设 `CONFIG_XNU_ARM64_16K_PAGES=n` + `CONFIG_XNU_NATIVE_CS_HASH_CACHE=y`）。K90 的 EL2/hypervisor 不允许 EL1 使用 16 KiB stage-1 页表；同机型可用的 HackiOS 内核也是 4K。
- 引导：沿用 K90 现有槽位布局，UEFI + UniXNU `DarwinBoot` 放在 `boot_b`（96 MiB 上限），Android 保留在另一槽位。
- GPU 路线：UniXNU 主线是 NativeMetal；A830 的当前可行路线是 `Adreno830` + `AdrenoMetal`（Turnip），详见 [docs/driver-port-map.md](docs/driver-port-map.md)。
- 不包含任何 Apple 固件或厂商固件；固件由使用者在本地从自有设备与官方 IPSW 提取。

## 当前进度

- **已通过真机**：UEFI 菜单、SPMI PMIC 按键（PWR=Enter、VOL±）、panic 屏；2 GiB 窗口下 DarwinBoot 退出 boot services 并交接内核；EL1 启动代码、页表构造、MMU 开启、`arm_init`。
- **已定位并修复**：16K 页表模式下 `msr SCTLR_EL1` 后卡死（改用 4K）；arm64e 缺少 `-fptrauth-function-pointer-type-discrimination` 导致原 corecrypto 的 `kmod_info.start` PAC 校验失败；XnuPrelink 24A446 符号缺失导致 corecrypto 调用未映射地址。
- **当前目标**：切到 iOS 27.2.1（24B156）；XnuPrelink 带 24B156 审查映射（`fixtures/fileset-24B156-symbols.json`），OS profile 提供 iPhone18,2 的 prelink roots 和 AMFI `early_security_init`。当前最小 annibale 内核与 24B156 kext 之间仍有 668 个未解析引用，bring-up 镜像暂时在 `[kernel.prelink]` 里用 `--allow-missing` 生成，后续再逐项清零。
- **尚未开始**：`bsd_init`、launchd、显示/触摸/存储/USB/GPU/网络/音频/基带等驱动和用户态；按 [docs/driver-port-map.md](docs/driver-port-map.md) 的优先级推进。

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
