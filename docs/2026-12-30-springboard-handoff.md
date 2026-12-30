# K90 (annibale) iOS 27.2.1 bring-up — 2026-12-30 交接

## 当前状态

- 设备：REDMI K90 `annibale`，SM8750。当前在 **Android ADB**，序列号 `35a6698b`，`adb devices` 可见 `35a6698b device`。
- 目标：UniXNU 内核 + iOS 27.2.1 (24B156 / V54AP)。目前内核已正常启动到 launchd，**SpringBoard 在用户态 SIGSEGV 崩溃**，launchd 随后发起重启；PSCI 重启正常，重启后回到 Android。
- **本轮未刷入**最新镜像。最新镜像带 PC/LR 崩溃诊断打印，已经编译和打包，但尚未测试。
  - `kernel.macho` SHA-256：`e1e8f96f074c9a1014f7ff9066260ac177986c62d9e6a6b8decc315e6333e9e2`
  - `boot.img` SHA-256：`d8a69176b824dd07924c1451520817e1d476b640020dbba011ed28317f24f589`
- 最后实际刷入并测试的是上一版带 `code0/code1` 诊断的镜像：
  - `kernel.macho`：`033b57254c61e69ef5da1215eac82f8f3c4fc98e2c5ecba0287a263beb53c36c`
  - `boot.img`：`c942a499cd42de3d61e11241229f2823036be4e9991417744e9b6576dc2e77ce`
  - 串口日志：`/tmp/tty-code.out` → `/tmp/tty-code.txt`

## 当前 SpringBoard 崩溃证据

最后测试日志里的 `CRASHNOTIFY`（已加入内核 `task_deliver_crash_notification` 诊断）：

```text
CRASHNOTIFY pid=29  etype=10 subcode=0x200000005 code0=0x5600001 code1=0x1d271c3f0
CRASHNOTIFY pid=114 etype=10 subcode=0x200000005 code0=0x5600001 code1=0x1d271c3f0
CRASHNOTIFY pid=144 etype=10 subcode=0x200000005 code0=0x5600001 code1=0x1d271c3f0
CRASHNOTIFY pid=146 etype=10 subcode=0x200000005 code0=0x5600001 code1=0x1988de328
CRASHNOTIFY pid=27  etype=10 subcode=0x200000006 code0=0x6000000 code1=0x0
CRASHNOTIFY pid=134 etype=10 subcode=0x20000000b code0=0xb100001 code1=0x54
com.apple.xpc.launchd|... <Critical>: rebooting due to critical process crashes: SpringBoard
```

- 最可能是 SpringBoard 的 pid 134（这条 `CRASHNOTIFY` 在 launchd 的 `critical process crashes: SpringBoard` 之后异步打印）：`subcode=0x20000000b` = SIGSEGV；`code0=0xb100001` 可解为 signal 11、exception type 1（`EXC_BAD_ACCESS`）、code 1（`KERN_INVALID_ADDRESS`）；`code1=0x54` 是故障地址。
- 即 SpringBoard 很可能在 **地址 0x54** 访问非法内存（空指针 + 0x54 形态）。
- 另外若干进程是 `SIGTRAP`/`EXC_BREAKPOINT`（code0 `0x5600001`），pid 27 是 `SIGABRT`；目前没有看到具体退出原因，也没有看到 backboardd / WindowServer 的启动日志。
- 尚未拿到 SpringBoard 崩溃时的 PC/LR。最新未刷入的内核在 `task_deliver_crash_notification` 中尝试用 `thread_getstatus(..., ARM_THREAD_STATE64, ...)` 打印 `pc/lr/fp/sp`；如果该调用返回失败，需要从 corpse kcdata 或其它位置补取线程状态。

## 已经完成的链路修复

### 1. LTO fileset reference + prelink

- `board.toml` 的设备钩子已改为 `device:scripts/build-fileset-reference-linux.py --lto`。
- 该钩子脚本在产物存在时会直接复用；修改内核源码后必须强制重建：
  ```sh
  cd /home/icecat/UniXNU
  UNIXNU_FORCE_FILESET_REFERENCE=1 ./unixnu build kernel -D ../UniXNU-annibale
  ```
- 由于本机没有匹配的 LLVM 24 `ld64.lld`，已用 `/var/tmp/llvm-annibale-1798019682/llvm-project` 构建并放在 `/home/icecat/llvm24-lld/bin/ld64.lld`；设备仓 `scripts/ld-lto-wrapper.sh` 负责在 LTO 中间链接阶段注入它。
- 当前 `prelink` 状态：`stubbed` 12（7 个组件），`missing` 0。
- **不要移除 `--allow-missing`**：现在移除会出现 `Incomplete pairing: 12 unresolved references`，严格模式还没到 0。

### 2. fileset 未映射 / 启动期 mapping 修复

已补入大量 reviewed 函数锚点和 data 锚点，当前剩余 stubbed 仅 12。近期新增锚点包括：

- `_decmpfs_lock_compressed_data`
- `_decmpfs_unlock_compressed_data`
- `_decmpfs_cnode_free`
- `_decmpfs_cnode_free` 相关的 decmpfs cnode 状态函数
- `_proc_self`
- `_zalloc` / `_zalloc_noblock`
- `_proc_is_forcing_hfs_case_sensitivity`
- `_proc_allow_low_space_writes`
- `_buf_setfilter`
- `_mac_label_set`
- `_vnode_getbackingvnode`
- `_csvnode_invalidate_flags`

对应 fixture：`/home/icecat/UniXNU/kits/XnuPrelink/fixtures/fileset-24B156-symbols.json`。

### 3. 关机 / 重启链路

- `vfs_unmountall` 最后阶段会卸载只读 `SystemOS` 卷，曾触发 `vnode_rele_ext` usecount underflow。已加入 `patches/xnu/zzzzzzzzzz-reboot-readonly-unmount.patch`：最后一轮跳过 `MNT_RDONLY`，Data 卷仍在第一轮正常卸载。
- `IOPlatformExpert.cpp` 的 `PEHaltRestartInternal` 在正常 shutdown 路径里需要经过 PM 通知/quiesce，可能卡到 30 秒导致 `Halt/Restart Timed Out`。设备补丁 `patches/xnu/zzzzzzzzzzzz-halt-restart-bypass.patch` 让正常 `kPEHaltCPU/kPERestartCPU/kPEUPSDelayHaltCPU` 直接进入 `native_platform_halt_restart`。
- `native_usb_debug.c` 的无条件 `native_platform_halt_restart` 使用 PSCI `SYSTEM_RESET` / `SYSTEM_OFF`；并在 `IOPlatformExpert::haltRestart()` 中通过 weak import 优先调用它，避免被 `AppleARMWatchdogTimer` 注册的 `PE_halt_restart` 覆盖。
- 实测结果：launchd 因 SpringBoard 崩溃请求重启后，设备不再卡在 `Halt/Restart Timed Out`，能自动重启回 Android。

### 4. UEFI USB 调试已移除

按照用户要求，从 UEFI 侧移除了 USB fastboot/log 通道，只保留内核侧 `NativeUsbDebug`：

- 删除 `UniXNU/package/UniXNUPkg/Library/UniXNULib/UsbFastboot.c`
- 从 `UniXNULib.inf` 移除该源文件
- 从 `Internal.h` 移除 `UniXNUUsb*` 声明
- 从 `Main.c` 移除 `UniXNUUsbStart()` / `UniXNUUsbLogAppend()` 调用
- 从 `Menu.c` 移除 `UniXNUUsbPoll()`、`UniXNUUsbBootRequested()`、`UniXNUUsbCrashPending()`
- 内核侧 `NativeUsbDebug`、`native-usb-debug=1`、`native-usb-debug-config` 全部保留

后果：

- UEFI 的 `K90UEFI01` fastboot 端点不再存在。
- fastboot 只有 LK `35a6698b`。
- UEFI 菜单等待 5 秒后超时自动继续，不需要也不能再执行 `fastboot -s K90UEFI01 oem continue`。
- `/dev/ttyACM0` 仍是内核侧 NativeUsbDebug 串口，串口捕获方式不变。

UEFI 固件已重新构建，`SILICIUM_UEFI.fd` 中已无 `UEFI fastboot/log server started` 字符串。

## 自动测试闭环（当前设备在 Android）

设备可以从 Android 自动进入 LK fastboot、刷入 boot.img、UEFI 5 秒自动继续、抓内核串口、等待系统因 SpringBoard 崩溃重启回 Android。可用：

```sh
/home/icecat/UniXNU-annibale/tools/k90-auto-cycle.sh \
  /home/icecat/UniXNU/out/annibale/ios-27.2.1-24B156/annibale/boot/boot.img \
  /tmp/tty-next.out
```

脚本步骤：`adb -s 35a6698b reboot bootloader` → 等 LK fastboot → `fastboot -s 35a6698b boot <boot.img>` → 等 `/dev/ttyACM0` → 抓 120 秒 → 等 `35a6698b device` 回到 Android。

注意：

- 串口捕获脚本是 `/tmp/tty-read-now.py`，只读 `/dev/ttyACM0`，不要写串口。
- 先 `sudo -n systemctl stop ModemManager`。
- 如果设备当前不在 Android，需要先手动进 Android；当前状态是 Android ADB。
- 抓到的日志末尾如果只到 `IOServicePH::systemHalt` 是捕获时间不够，不代表重启卡住；设备随后会回到 Android。

## 下一步

1. 刷入当前未测试的 PC/LR 诊断版 `boot.img`：`d8a69176b824dd07924c1451520817e1d476b640020dbba011ed28317f24f589`（用上面的自动循环脚本，从 Android 开始）。本次交接没有刷入。
2. 查看 `CRASHNOTIFY` 中 SpringBoard（通常 pid 会在 134 附近）是否包含 `pc/lr/fp/sp`。若没有，检查 `thread_getstatus` 是否对 corpse 线程返回 `KERN_TERMINATED`，需要从 `corpse_info` 的线程状态或其它位置补充 PC。
3. 用 PC/LR 定位 SpringBoard 在 `0x54` 的空指针访问来源。当前怀疑与启动期显示/图形服务（backboardd/WindowServer/IOGPU）或 SpringBoard 依赖的 Mach 服务缺失有关，但尚未证实。
4. 如需继续查看其它崩溃，日志中 pid 29/114/144/146 的 `SIGTRAP (code0=0x5600001)`、pid 27 的 `SIGABRT (0x6000000)` 也应记录，可能解释 backboardd/辅助服务为什么没起来。
5. 确认 SpringBoard 修复前，不要移除 `--allow-missing`，也不要把设备留在 fastboot；测试完成后让它自动回到 Android 即可。

## 关键路径

- 主仓：`/home/icecat/UniXNU`
- 设备仓：`/home/icecat/UniXNU-annibale`
- 当前内核：`/home/icecat/UniXNU/out/annibale/ios-27.2.1-24B156/annibale/kernel/kernel.macho`
- 当前 boot：`/home/icecat/UniXNU/out/annibale/ios-27.2.1-24B156/annibale/boot/boot.img`
- 当前串口日志（最后已测试版）：`/tmp/tty-code.txt`
- UEFI：`/home/icecat/uefi-annibale`
- 自动循环脚本：`/home/icecat/UniXNU-annibale/tools/k90-auto-cycle.sh`
- 设备补丁系列：`/home/icecat/UniXNU-annibale/patches/xnu/series`
- 关键新增补丁：
  - `patches/xnu/zzzzzzzzzz-reboot-readonly-unmount.patch`
  - `patches/xnu/zzzzzzzzzzz-halt-restart-psci.patch`
  - `patches/xnu/zzzzzzzzzzzz-halt-restart-bypass.patch`
  - `patches/xnu/zzzzzzzzzzzzz-crash-notify-log.patch`
  - `patches/xnu/zzzzzzzzzzzz-corecrypto-isa-clang.patch`
