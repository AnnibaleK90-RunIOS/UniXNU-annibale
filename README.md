# UniXNU-annibale

REDMI K90（`annibale`，SM8750 / 骁龙 8 至尊版，Adreno 830）的 [UniXNU](https://github.com/UniXNU/UniXNU) 设备端口仓库。

> **状态：UEFI 固件已能构建，系统尚不可启动。** 当前完成了 UniXNU format 2 配置解析与 `uefi-annibale` 的 UniXNU 模块集成，`./unixnu build firmware` 可产出 3 MiB `SILICIUM_UEFI.fd`；内核、payload、用户态与板级硬件输入仍未完成。
>
> 主机侧已完成：`./unixnu defconfig`、`fetch`、`status`、`tree` 与 `porting-record.py check` 均通过（UniXNU `6a8a363`），`unixnu.lock` 已固定源码提交；`annibale.dts` 已启用 8 个 CPU 并能用 `dtc` 编译，内存与其余外设节点仍是占位。

## 范围与目标

- 设备：REDMI K90，代号 `annibale`，SoC SM8750。
- 默认 OS profile：`ipados-27.0.1-24A446`（UniXNU 当前已有的 27 代 profile）。独立的 iOS 27 profile（iPhone 17 身份）是后续工作。
- 引导：沿用 K90 现有槽位布局，UEFI + UniXNU `DarwinBoot` 放在 `boot_b`（96 MiB 上限），Android 保留在另一槽位。
- GPU 主线使用 NativeMetal；Adreno 830 的 NativeMetal/内核驱动支持是当前最大的缺口，详见 `porting.toml` 的 GPU 区域。
- 不包含任何 Apple 固件或厂商固件；固件由使用者在本地从自有设备与官方 IPSW 提取。

## 文件说明

| 路径 | 作用 |
| --- | --- |
| `board.toml` | format 2 板级配置：板名、SoC 源、OS profile、组件选择、payload 与启动镜像限制 |
| `feeds.toml` | 共享 SM8750 SoC 仓固定提交（当前为社区仓库 `IssacL04/UniXNU-sm8750-common` 的 `feaa135d…`） |
| `porting.toml` | 端口记录：13 个区域的输入、配置、完成条件与当前缺口，全部为 `planned` |
| `configs/` | `annibale_defconfig`（默认 16 KiB CPU + 4 KiB GPU SMMU）与可选的 `annibale_4k_defconfig`，均为模板副本，待按 K90 驱动核对 |
| `dts/annibale.dts` | 板级设备树骨架，包含 `sm8750.dtsi`，内存与 CPU 节点为占位 |
| `patches/xnu/series` | 板级 XNU 补丁列表，当前为空 |
| `proprietary-files.txt` | 固件输入清单，待从 K90 原厂固件填充哈希 |
| `scripts/package.sh` | UniXNU 通用打包脚本（原样保留，不修改） |
| `.github/workflows/` | 端口记录检查与打包工作流（后者待 `uefi-annibale` 与固件就绪后才能运行） |
| `package/` | 板级打包资源目录，当前为空 |

## 接入 UniXNU 主仓后的流程

在一个包含 UniXNU 主仓和本设备仓的目录里：

```sh
cd UniXNU
./unixnu defconfig annibale_defconfig -D ../UniXNU-annibale
./unixnu fetch -D ../UniXNU-annibale
./unixnu status --json -D ../UniXNU-annibale
./unixnu tree -D ../UniXNU-annibale
python3 scripts/porting-record.py check --device ../UniXNU-annibale
```

打包脚本（待输入补全后）：

```sh
../UniXNU-annibale/scripts/package.sh --dry-run --os 27 --page-size 16k --gpu-backend native
```

## Linux 主机构建注意事项

Linux 主机上 `./unixnu build kernel` 依赖 `/opt/unixnu-linux`（UniXNU 的 `scripts/linux/setup-toolchain.py`），另外还需要：

- CMake 3.26 以上（libdispatch 要求，Ubuntu 22.04 自带的 3.25 不够）。
- `unifdef` 2.12 以上（2.10 解析 `bsd/net/pfvar.h` 会报 premature EOF）。
- 打了 `patches/toolchain/clang-ptrauth-auth-null.patch` 的 clang 24（补上 XNU 使用的四参数 `__ptrauth(..., "authenticates-null-values")`；补丁取自 `dddqmmx/UniXNU-diting`，Apache-2.0 WITH LLVM-exception，对应 LLVM `58c46bae`）。

## 下一步

1. 已建 `uefi-annibale` 并跑通固件构建（提交 `2b68c31`），下一步补内核与 payload 构建输入。
2. 从 K90 原厂 DTS 与现有 HackiOS 文档收集内存图、CPU/GIC、UFS、显示、触摸、电源、无线与基带输入，逐项写进 `dts/annibale.dts` 与 `porting.toml`。
3. 决定页表模式（16 KiB / 4 KiB CPU）并核对 K90 现有 DMA/IOMMU 驱动。
4. 评估 iOS 27 独立 profile 与 27 的 ABI 差异（`_posix_spawnattr`、共享区大小等）。
5. 跟进 Adreno 830 的 NativeMetal 支持，决定移植现有 AIR 驱动还是补 A830 后端。
6. 在获得并核对实测结果前，保持 `porting.toml` 中各区域为 `planned`，不要提前写成已验证。

## 参考

- [UniXNU 移植文档](https://unixnu.com/porting/)
- [UniXNU 设备仓库格式](https://unixnu.com/porting/device-repository)
- [UniXNU 组件目录](https://unixnu.com/reference/components)
- [UniXNU 迁移指南](https://unixnu.com/porting/migration)
- K90 HackiOS 工作区：[AnnibaleK90-RunIOS/hackios-redmi-k90-annibale](https://github.com/AnnibaleK90-RunIOS/hackios-redmi-k90-annibale)
- 同 SoC 参考端口：[UniXNU-Pagani_SM8750](https://github.com/Shad0w23333/UniXNU-Pagani_SM8750)、[UniXNU_dodge_SM8750](https://github.com/lihenggui/UniXNU_dodge_SM8750)

## 许可

本仓库以 BSD-2-Clause-Patent 发布，许可证全文见 `LICENSE`；模板与 `scripts/package.sh` 来自 UniXNU 项目，版权归其贡献者所有。
