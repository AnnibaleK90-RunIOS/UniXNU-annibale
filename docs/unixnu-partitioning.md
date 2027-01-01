# K90 UniXNU 动态分区

这篇说明把 REDMI K90（`annibale`）上 Android 的 `userdata` 尾部划出一块名为 `unixnu` 的分区。它沿用 HackiOS K90 在 Android root 会话内完成的在线缩容顺序，不依赖 TWRP：先用 `F2FS_IOC_RESIZE_FS` 缩小已挂载的 `/data`，再在同一个会话里写入主备 GPT。UniXNU 的不同之处是只创建一个 Linux 类型分区，不再创建 HackiOS 的 `darwin`、`darwin_var` 和 `darwin_nvram`。

工具只分区，不格式化、不写根镜像、不改 `board.toml`。分区完成后，根镜像与 Data seed 仍由 UniXNU 的 `build userdata`、`build payload` 流程生成并刷入 `unixnu`。

## 前提

- 设备是 K90，目标盘是 4096 字节逻辑扇区的 UFS LUN 0，`userdata` 是最后一个已占用分区，后面还有空闲 GPT 槽位。
- Android 正在运行，`/data` 已挂载为 F2FS（4096 字节块、2 MiB segment），并能通过 `su` 取得 root。
- 主机有 Python 3.10+、ADB 和 clang/lld。
- 分区会改变 Android 的 `userdata` 容量。执行前确认重要数据已备份，并保持供电稳定。

## 1. 构建 Android 缩容助手

```sh
scripts/partition/build.sh
```

产物 `scripts/partition/f2fs-resize` 是不依赖 libc 的静态 AArch64 程序，`apply` 会把它推到 `/data/local/tmp`。

## 2. 读取当前状态

```sh
python3 scripts/unixnu-partition.py inspect \
  --serial "$ANDROID_SERIAL" \
  --output out/unixnu-partition/inspect
```

`inspect` 通过 root ADB 读取 LUN 0 首尾各 8 个扇区、F2FS 超级块和 `/proc/fs/f2fs/<device>/segment_info`，校验主备 GPT；两副本的属性位可以不同，后续会分别保留。输出目录里是只读快照和目标文件，不会改手机。

## 3. 选择大小并生成方案

```sh
python3 scripts/unixnu-partition.py plan \
  --input out/unixnu-partition/inspect \
  --size-gib 128 \
  --output out/unixnu-partition/plan-128
```

`--size-gib` 接受小数，但换算后必须是 1 MiB 的整数倍，例如 `128`、`32.5`、`128.125`；需要精确到任意 MiB 时用 `--size-mib 131073`。`unixnu` 的容量正好等于请求值，末端按 1 MiB 向下对齐，较小的小尾巴会落在未分配间隙里。脚本会拒绝过大、过小、已有 `unixnu`、没有空闲 GPT 槽位或 F2FS 不占满当前 `userdata` 的状态。

`plan` 还会把新的 F2FS 大小对齐到完整 2 MiB segment，并检查边界之后的 segment 是否全为空。默认情况下，尾部 segment 仍有有效块时脚本直接拒绝，方案需要换更大的分区或先让 F2FS 回收尾部空间。K90 的 256 GiB 方案会切到当前活跃数据段之前，因此使用显式重定位选项：

```sh
python3 scripts/unixnu-partition.py plan \
  --input out/unixnu-partition/256-inspect \
  --size-gib 256 --allow-relocation \
  --output out/unixnu-partition/256-plan
```

带 `--allow-relocation` 时，`plan` 会把尾部有效段数和块数写入 `plan.json`，`apply` 随后调用 Android 内核的 `F2FS_IOC_RESIZE_FS`。该 ioctl 会先把落在目标范围外的当前段移走，运行前台 GC 释放尾部，再缩小超级块。若内核返回 ENOSPC、`EAGAIN` 或缩容后的超级块与计划不符，`apply` 在写 GPT 之前停止。`apply` 不需要额外的重定位参数，它会读取 `plan.json` 中的 `allow_relocation`。

输出目录里的 `plan.json` 记录：

- `userdata` 的新起止 LBA 和块数；
- `unixnu` 的起止 LBA、容量、Linux filesystem data 类型 GUID；
- F2FS 缩容前后的块数、主段数量；
- 新主备 GPT 文件的 SHA-256。

`plan` 仍只写主机文件。检查打印出来的区间和 `plan.json` 后再继续。

## 4. 应用

```sh
python3 scripts/unixnu-partition.py apply \
  --plan out/unixnu-partition/plan-128/plan.json \
  --serial "$ANDROID_SERIAL" \
  --helper scripts/partition/f2fs-resize \
  --yes
```

`apply` 会重新读取设备并比对 GPT、F2FS 容量和磁盘大小；全部与方案一致才继续。执行顺序是：

1. 把缩容助手和新 GPT 镜像推到 `/data/local/tmp/unixnu-partition-*`，重新检查 F2FS 尾部 segment。
2. 用 `F2FS_IOC_RESIZE_FS` 缩小 `/data`，回读超级块确认块数与主段数。
3. 先写备份 GPT 的表和头，再写主 GPT 的表和头。
4. 回读主备 GPT，逐字节核对后提示重启。

这一步不要断电，不要在写完前重启。脚本不自动重试或回滚。F2FS 已缩但 GPT 未完成时，脚本会停下并报告阶段；不要把部分写入的 GPT 当成成功结果。备份 GPT 已开始写后若出现不一致，保留现场并先检查主备表，不要直接格式化。

成功后重启 Android，再在 root shell 中验证：

```sh
adb -s "$ANDROID_SERIAL" reboot
# 等系统启动并重新取得 root 后
python3 scripts/unixnu-partition.py verify \
  --plan out/unixnu-partition/plan-128/plan.json \
  --serial "$ANDROID_SERIAL"
```

`verify` 检查两个 GPT 副本、`unixnu` 的范围，以及 F2FS 是否落在新的 `userdata` 内。此时 Android 仍应正常启动，`unixnu` 仍未格式化。之后把方案中的范围填进 `board.toml`：

```toml
[userdata]
partition = "unixnu"
first_lba = <plan.json 里的 unixnu.start>
last_lba = <plan.json 里的 unixnu.end>
lba_bytes = 4096
```

并在内核参数里指定 `native-ufs-partition=unixnu`。Data 种子的大小仍按根镜像和分区容量用 `seed-data-grow.py --auto --userdata-bytes <unixnu.bytes>` 计算，不要直接把整个 `unixnu` 容量当成 Data 大小。

## 失败与边界

- `segment_info` 读不到、F2FS 不覆盖整个 `userdata` 时，`plan` 拒绝生成方案；先重启 Android 让 `fs_mgr` 完成扩容。
- 尾部段非空时默认拒绝；确认内核支持在线 F2FS 重定位并接受移动尾部数据的风险后，才使用 `--allow-relocation`。缩容前保留 `inspect` 快照和原始 GPT 备份。
- `apply` 开始前会检查 `--yes`，没有它不会执行破坏性写入。
- 这里的分区操作依赖 Android 内核的在线缩容能力；原厂 recovery 不参与。源码和文档不记录设备序列号或本机目录，命令统一使用 `ANDROID_SERIAL` 等占位符。
