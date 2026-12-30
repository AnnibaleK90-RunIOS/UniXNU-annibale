/*
 * UniXNU boot hook for the HackiOS K90 hardware port.
 *
 * Runs after devfs is mounted (IOKit, root filesystem and the NativeUsbDebug
 * T733 channel are up).  Boot arguments select the stages independently so the
 * bring-up can be bisected without rebuilding:
 *   hackios_port=1     both GPU and display
 *   hackios_gpu=1      only adreno8_init() (reads adreno8* arguments itself)
 *   hackios_display=1  only IOMobileFramebuffer / backlight publication
 */
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <pexpert/pexpert.h>
#include "MiniDrivers.h"

extern "C" void adreno8_init(void);

extern "C" void
hackios_port_boot(void)
{
    static bool booted = false;
    uint32_t master = 0, gpu = 0, display = 0;
    IOService *root;

    if (booted) {
        return;
    }
    booted = true;
    (void)PE_parse_boot_argn("hackios_port", &master, sizeof(master));
    (void)PE_parse_boot_argn("hackios_gpu", &gpu, sizeof(gpu));
    (void)PE_parse_boot_argn("hackios_display", &display, sizeof(display));
    if (master != 0) {
        gpu = display = 1;
    }
    if (gpu == 0 && display == 0) {
        IOLog("HackiosPort: compiled in, inert (add hackios_port=1 or hackios_gpu=1 / hackios_display=1)\n");
        return;
    }
    root = IOService::getServiceRoot();
    IOLog("HackiosPort: boot hook gpu=%u display=%u root=%p\n", gpu, display, root);
    if (gpu != 0) {
        adreno8_init();
    }
    if (display != 0 && root != NULL) {
        MiniIOSurfaceStart(root);
        MiniM2ScalerStart(root);
        MiniAppleJPEGStart(root);
        MiniIOMobileFramebufferStart(root);
        MiniAppleARMBacklightStart(root);
    }
}
