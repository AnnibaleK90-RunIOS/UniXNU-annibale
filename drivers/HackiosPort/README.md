# HackiOS hardware port (K90 annibale)

This directory holds device-local ports of the K90 HackiOS hardware drivers into the
UniXNU component and patch model. Upstream HackiOS files retain their original
licenses and notices; see `NOTICE.md` and the per-file headers. Built artifacts stay
in the cloud build workspace (`UniXNU/out/annibale/...`) and are never committed here.

Planned subsystems are tracked in `docs/hw-port-matrix.md`. The first porting target
is the Adreno 830 GPU and display hardware path from HackiOS (`bsd/dev/adreno8`,
`iokit/Kernel/AnnibaleGPU*`, `MiniIOMobileFramebuffer`, `MiniAppleARMBacklight`).


## Build and boot switches

- The XNU-shaped overlay is no longer injected by `scripts/build-hackios-gpu.py`.
  The support sources and the kernel boot hook are built as the
  `AnnibalePlatform` component archive; `board.toml` lists that component and
  the XNU boot call is the `zzzzzzzzzzzzzzzzzzzzzz-annibale-platform-boot.patch`
  patch series entry.
- Hardware initialization is native and default-on. The boot hook publishes
  IOSurface/M2Scaler/JPEG/IOMobileFramebuffer/backlight, starts the GPU ladder
  and input/button/SMC services without `hackios_*` boot switches.
- GPU firmware is staged locally under `drivers/HackiosPort/firmware/`
  (gitignored; hashes in that directory's README).  At least the four
  `gen80000_*` blobs are needed for the step-10/18/19 GPU bring-up.
- The OS profile excludes the original graphics/backlight kexts from the
  prelink closure (`!com.apple.driver.AppleARMPlatform`,
  `!com.apple.iokit.IOMobileGraphicsFamily`, `!com.apple.iokit.IOSurface`,
  `!com.apple.iokit.IOGPUFamily`, and the M2Scaler/JPEG kexts) so the
  HackiOS stand-in classes do not collide in OSMetaClass.

Known limit as of 2026-12-31: the GPU reaches step 23 and publishes
`AnnibaleGPU`; the display driver programs DCS/DSI/DPU and reports 120 Hz
flip on 1206x2622 buffers, but iOS 27.2.1 userland `SpringBoard`/`backboardd`
still does not submit a swap and is repeatedly restarted by the watchdog.
