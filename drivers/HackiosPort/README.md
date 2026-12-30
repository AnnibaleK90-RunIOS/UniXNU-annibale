# HackiOS hardware port (K90 annibale)

This directory holds device-local ports of the K90 HackiOS hardware drivers into the
UniXNU component and patch model. Upstream HackiOS files retain their original
licenses and notices; see `NOTICE.md` and the per-file headers. Built artifacts stay
in the cloud build workspace (`UniXNU/out/annibale/...`) and are never committed here.

Planned subsystems are tracked in `docs/hw-port-matrix.md`. The first porting target
is the Adreno 830 GPU and display hardware path from HackiOS (`bsd/dev/adreno8`,
`iokit/Kernel/AnnibaleGPU*`, `MiniIOMobileFramebuffer`, `MiniAppleARMBacklight`).
