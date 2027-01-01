# K90 UniXNU 完整安装与全新部署

本文记录 REDMI K90（`annibale`，序列号用 `ANDROID_SERIAL` 表示）在已划出 256 GiB `unixnu` 分区之后，生成 UniXNU 全套产物并部署到 B 槽的完整流程。A 槽 Android 保持不变，用于回退。

## 1. 前提与约定

- Android 位于 A 槽，`su` 可用；`unixnu` 已在 GPT 中，大小为 256 GiB。
- B 槽用于 UniXNU，`boot_a` 不写。
- 本流程使用 `data-amfi.dbr` 作为已验证的 2 GiB Data 开发种子；若要 Data 卷占满剩余空间，需要在 macOS 上运行 `seed-data-grow.py`，Linux 侧不能完成该增长步骤。
- 编译产物在 `nextmoe-build` 生成，本地只保留源码和最终取回的产物。

## 2. 生成产物

在 UniXNU 主仓同步设备仓和 UEFI 仓后，云端依次执行：

```sh
./unixnu build kernel -D ../UniXNU-annibale -j 14
./unixnu build package -D ../UniXNU-annibale -j 14
./unixnu build firmware -D ../UniXNU-annibale --uefi ../uefi-annibale -j 14
./unixnu build payload -D ../UniXNU-annibale --uefi ../uefi-annibale \
  --data-ramdisk $HOME/k90-builds/data-amfi.dbr \
  --unique-chip-id 00000001 -j 14
./unixnu bootimg -D ../UniXNU-annibale --uefi ../uefi-annibale \
  --dtb out/annibale/ios-27.2.1-24B156/annibale/device-tree/hardware.dtb
```

本地生成 SHNGROOT 根镜像：

```sh
./unixnu build userdata -D ../UniXNU-annibale
```

主要产物位于 `out/annibale/ios-27.2.1-24B156/annibale/`：

| 产物 | 用途 | 目标分区 |
| --- | --- | --- |
| `kernel/kernel.macho` | 内核 | 打包进 payload |
| `payload/payload.img` | 内核、ADT、trust cache、Data seed | 打包进 boot |
| `boot/boot.img` | 原始 UniXNU 引导镜像，约 60.4 MB | 不能直接刷入 `boot_b` |
| `userdata/userdata-root.img` | SHNGROOT 根镜像，约 16.9 GB | `unixnu` |

`board.toml` 的 `[bootimg.image]` 必须包含非零 OS 版本：

```toml
[bootimg.image]
header_version = 4
embed_ramdisk_in_kernel = true
ramdisk_compression = "uefi-chunks"
os_version = "15.0.0"
os_patch_level = "2026-02"
```

K90 ABL（`LinuxLoader.efi`）在启动槽位镜像时会检查 `boot.img` 的 OS version；为 0 时会打印 `Boot image header OS version == 0` 并拒绝启动。原始 UniXNU 镜像还需要一个有效的 AVB `AVBf` 页脚，否则 `boot_b` 末尾残留的旧页脚会指向已被覆盖的 vbmeta，导致 LK 在第一次尝试时把 B 槽标为 unbootable 并回退 A 槽。

## 3. 封装可刷入的 boot_b 镜像

`avbtool` 可以为原始 boot 镜像补 96 MiB 分区大小并写入自包含的 AVB hash footer。K90 原厂 `boot_a` 的盐值和 rollback index 如下：

```sh
AVBTOOL=${K90_AVBTOOL:-$HOME/k90-nx-port/hackios-xnu-kernel/prebuilt/avb/avbtool.py}
cp out/annibale/ios-27.2.1-24B156/annibale/boot/boot.img /tmp/unixnu-boot.img
python3 "$AVBTOOL" add_hash_footer \
  --image /tmp/unixnu-boot.img \
  --partition_size 100663296 \
  --partition_name boot \
  --hash_algorithm sha256 \
  --salt b99ee1d9b485c77b089fc8f237c0fa43dacd3feb6b509d312fe095d3a77ac988 \
  --algorithm NONE \
  --rollback_index 1769904000 \
  --rollback_index_location 0
```

输出镜像必须是 100,663,296 字节，`avbtool info_image` 应显示 `Algorithm: NONE`、`Partition Name: boot` 和非零 rollback index。

## 4. 备份

在刷写前保存以下分区到主机备份目录：

- LUN 0 主备 GPT 首尾各 8 个扇区；
- B 槽当前 `boot_b`、`init_boot_b`、`vendor_boot_b`、`dtbo_b`、`vbmeta_b`、`vbmeta_system_b`；
- A 槽作为 B 槽对齐来源的对应镜像。

本次实际部署使用 `$BACKUP_DIR` 作为备份目录，文档中的分区哈希均来自该次备份。

## 5. 刷写与 B 槽引导

### 5.1 对齐 B 槽固件

K90 B 槽当前可能残留旧 HackiOS 固件；部署前使 B 槽启动链与 A 槽一致（只写 `_b`）：

```sh
fastboot flash init_boot_b   <A 槽 init_boot_a 镜像>
fastboot flash vendor_boot_b <A 槽 vendor_boot_a 镜像>
fastboot flash dtbo_b        <A 槽 dtbo_a 镜像>
fastboot flash vbmeta_system_b <A 槽 vbmeta_system_a 镜像>
```

实际部署中 B 槽这些分区与 A 槽逐字节一致，校验哈希见 `docs/unixnu-install.md` 的部署记录。

### 5.2 关闭 B 槽验证并刷入引导

用 A 槽 vbmeta 镜像作为基础，重新写入 B 槽 vbmeta 并关闭 verity/verification：

```sh
fastboot --disable-verity --disable-verification flash vbmeta_b <vbmeta_a.img>
fastboot flash boot_b <已封装 AVB 页脚的 boot.img>
```

`vbmeta_b` 回读的 flags 应为 `0x3`（大端字段）；本次实际回读为 `0x3`。必须刷完整的 96 MiB 镜像，而不是原始的 60.4 MiB `boot.img`。

### 5.3 刷写 unixnu 根镜像

```sh
fastboot erase unixnu
fastboot flash unixnu <userdata-root.img>
```

`unixnu` 分区必须是精确 256 GiB（`274877906944` 字节），根镜像大小约 16.9 GB。刷写完成后回读 `unixnu` 的第一个 4096 字节块，应得到 `userdata-root.json` 中的 `manifest_sha256`。

### 5.4 激活 B 槽

```sh
fastboot set_active b
fastboot getvar current-slot
fastboot getvar slot-unbootable:b
fastboot reboot
```

要求 `current-slot: b` 且 `slot-unbootable:b: no`。本次 `boot_b` 封装后成功通过 K90 LK 的镜像检查，启动到 iOS 锁屏。

## 6. 返回 Android 与槽位注意事项

UniXNU 不调用 Android `boot_control` 的 successful 标记；从 B 槽启动后 `slot-successful:b` 仍为 `no`，重试计数会按 LK 规则递减。开发时若 B 槽因重试计数归零被标记不可引导，重新执行 `fastboot set_active b` 即可恢复。需要回 Android：

```sh
fastboot set_active a
fastboot reboot
```

确认 `ro.boot.slot_suffix=_a`、`/data` 约 221 GiB、`su` 可用。

## 7. 本次部署结果

- 云构建 `20270101T021159Z-15bbc7`：kernel、package、firmware、payload、bootimg。
- 云构建 `20270101T023136Z-afba97`：设置 `os_version=15.0.0`、`os_patch_level=2026-02` 后重新打包 payload/bootimg。
- 最终原始 `boot.img`：60,391,424 字节，SHA-256 `a3998a18649390e6810ad1459d3b3e9245fe2c9829a364883576b67584c2ab92`。
- 封装后的 `boot_b`：100,663,296 字节，SHA-256 `a9ab1d9028975535c99bfd0000e2d18ed8066498d106c7581bf61ae5ccc4d5c6`。
- 根镜像：16,904,093,696 字节，SHA-256 `0f1b5c3ae3837a8b82affe59ead1918c4645fc6ee3d888eac25cd0bc491b187e`。
- B 槽实际启动：进入 iOS 锁屏后设备失去 USB 并停止响应，锁屏后的运行稳定性仍需继续调试；引导链、分区、根镜像和 payload 均已通过。
- A 槽回退已实测：切回 A 槽后 Android 正常启动，`/data` 保持 221 GiB。
