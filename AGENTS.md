# UniXNU-annibale agent guide

本仓库是 REDMI K90（`annibale`，SM8750，Adreno 830）的 UniXNU format 2 设备端口，当前处于骨架阶段。它负责板级 DTS、外设接线、组件选择、固件输入、分区布局和打包；共享 SoC 资源放在 SoC 仓，可复用驱动放在组件仓，不堆在这里。

## 动手前必读

| 场景 | 必读 |
| --- | --- |
| 任意改动 | [Porting](https://unixnu.com/porting/)、[device repository](https://unixnu.com/porting/device-repository)、[component catalog](https://unixnu.com/reference/components) 以及 UniXNU 主仓的 `components.toml` |
| 硬件输入 | [Device tree](https://unixnu.com/porting/device-tree)、[matching](https://unixnu.com/drivers/device-tree-matching)、所选 SoC 仓的 README、AGENTS、`soc.toml` 与 DTSI |
| 组件选择 | 该组件的站点页、README、构建命令、依赖与源码 |
| 内核与补丁 | [Source and patches](https://unixnu.com/xnu/source-and-patches)、[patch reference](https://unixnu.com/xnu/patch-reference)、所选 OS profile |
| 镜像 | [Prelink](https://unixnu.com/concepts/prelink)、[payload](https://unixnu.com/concepts/payload)、[UEFI](https://unixnu.com/porting/uefi-firmware) |
| 验证 | [Building](https://unixnu.com/building)、[bring-up](https://unixnu.com/porting/bring-up) |
| 迁移 | [Migration](https://unixnu.com/porting/migration) |

## 工作约束

- 先查组件目录与现有设备端口（同 SoC 的 OnePlus 13T、OnePlus 13）再决定新增代码；可复用驱动放组件仓，SoC 通用部分放 SoC 仓。
- 硬件地址、内存映射、中断、固件哈希、分区几何必须来自 K90 板级证据，不要从其他机型抄常量。未知就保留 `REQUIRED_`/占位并写进 `porting.toml`。
- 默认为 16 KiB CPU + 4 KiB GPU SMMU 混合页表（`[arch] page_size = 16384`），可选的 4 KiB CPU 配置由 `annibale_4k_defconfig` 提供；在第一次内核构建前先核对 K90 DMA/IOMMU 驱动的假设。
- GPU 主线为 `NativeMetal`（`--gpu-backend native`）；`AdrenoMetal`/`--gpu-backend m2v` 只是已弃用的回退。Adreno 830 的支持目前不在官方组件目录中。
- 保持 `scripts/package.sh` 原样，不修改；板级差异只写进 `board.toml`、`package/` 和板级脚本。
- K90 的 `boot_b` 为 96 MiB，`[bootimg] max_image_bytes = 100663296` 不可放宽；任何刷写前先保留可回退的 `boot-ios.img`，不要碰 Android 所在槽位。
- 触及 K90 现有 HackiOS 源码或设备操作时，遵守 [hackios-redmi-k90-annibale](https://github.com/AnnibaleK90-RunIOS/hackios-redmi-k90-annibale) 的 AGENTS.md 约束（分区备份、单机串行测试、日志与大目录检索限制）。
- 端口记录（`porting.toml`）随实际进展更新；没有实测证据前保持 `planned`，不要提前写成 `host-verified` 或 `device-verified`。

## 本地构建与排查

```sh
cd UniXNU
./unixnu defconfig annibale_defconfig -D ../UniXNU-annibale
./unixnu fetch -D ../UniXNU-annibale
./unixnu status --json -D ../UniXNU-annibale
python3 scripts/porting-record.py check --device ../UniXNU-annibale
scripts/porting-record.py --help
```

打包脚本（当前仅 `--dry-run`，会报告未填的 `REQUIRED_` 项）：

```sh
../UniXNU-annibale/scripts/package.sh --dry-run --os 27 --page-size 16k --gpu-backend native
```

更多细节见 `README.md` 与 [UniXNU 文档](https://unixnu.com/porting/)。
