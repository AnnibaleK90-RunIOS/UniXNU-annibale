# K90 24B156 V57AP boot-min

在 `/home/icecat/rework` 执行：

```sh
node /home/icecat/dsh-remote-build/bin/nextmoe-remote run --project . -- 'K90_BUILD_HOST=nextmoe-build ./unixnu prelink-auto run --reuse-native'
```

去掉 `--reuse-native` 重建 native 和 RELEASE LTO。工作目录为远端 UniXNU 的
`out/annibale/ios-27.2.1-24B156-v57ap-strict-auto/annibale/prelink-auto`。
查看 `run.json` 和各阶段日志。`status --out DIR` 查看扫描结果。
严格状态以 run.json 为准。失败不得签发镜像。正式 profile 仍为过渡配置。

审核文件与 fixture 同目录，后缀 `.reviews.json`。以 original 的十六进制字符串为键，
复制 proposals.json 的对应项，增加 identity_evidence、abi_evidence 两项审核说明和
fixups_reviewed=true。审阅反汇编、调用约定和指针鉴权后才能传 `--accept-nominations`。
只把审核过的变更手工同步回本地。数据、歧义和未实现服务保持阻塞。

boot-min 验收：核对 24 项闭包、无切断路径、严格 missing/stubbed 为零、XML 与独立重建检查通过，
随后实机验证 APFS 挂载、AMFI、sandbox 和 HID。GPU、AV、显示和 Scaler 后移。
active replace 需要 board 选中组件及 provider/service/abi/lifecycle/failure_mode/verification。

主机用 `python3 tools/k90-auto/prelink-debug.py manifest.json --queue queue.json < panic.log`。
输入完整日志，可来自串口或 `adb logcat -d`。清单含 uuid、slide、image、map 及后两项的
`_sha256`。执行模式另需 rollback、rollback_sha256；仅使用临时 fastboot boot。
`--uart /dev/ttyUSB0`、`--adb`、`--log PATH` 任选一种监听，收到结束标记或 panic 后静默两秒处理一次。
`--execute` 成功时从远端取回清单和镜像到队列同级唯一目录，按清单逐项校验。每次新镜像需更新 UUID 和 slide。
当前 254 个 D 级目标阻塞。正式配置保留 `--allow-missing`，仅在严格构建返回零、报告无 missing/stubbed、
XML 与重建验收完成后才能推广严格配置。远端不回写本地。
硬件门槛：核实 PMK8550 SDAM 偏移 0x48 写 2 并读回后才能 PSCI reset；
常驻 EL2 另需验证入口异常级、独占 USB 控制器、保留共享页及 HVC 向量。均未上机。
`tools/k90-auto/recovery.c` 和 `uefi-annibale/Platforms/Xiaomi/K90Recovery/Monitor.c` 为默认不链接的 hardware-unverified 接口。
先确认 PMIC 外设和 SMC conduit，再验证受控复位后 fastboot 枚举；EL2 必须先保留一致性 4 KiB 页，
接入退出 Boot Services 后仍可用的 USB 回调和异常分派，再验证 HVC 0x4b90 的日志与结束标记。
