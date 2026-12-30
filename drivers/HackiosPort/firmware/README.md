# K90 GPU firmware staging (not committed)

Place the Redmi K90 (SM8750 / Adreno 830) firmware here before a GPU-enabled build:

- `gen80000_gmu.bin` — 88896 bytes, sha256 `1ad8175e6cd01ea76c64d20b83600038c52dd29844b48d57b11b769b038863a5`
- `gen80000_sqe.fw` — 111892 bytes, sha256 `9c8f009bea112d7c06dd2ccb67e889999459e53b92f0f4859f5ea0db067ad6b5`
- `gen80000_aqe.fw` — 25340 bytes, sha256 `f04cb97e1e629b9003a26c5670b8f7e5b7bfeca95d35b2abd581fd8672efed20`
- `gen80000_zap.mbn` — 12088 bytes, sha256 `3ebc2e965833030d277e0e7f2da3877dc4c0e465d1190a9b5f3c6f47f97c4563`

The build script turns them into a read-only C blob compiled into the kernel
(`__DATA_CONST`) and does not commit the Qualcomm binaries.
