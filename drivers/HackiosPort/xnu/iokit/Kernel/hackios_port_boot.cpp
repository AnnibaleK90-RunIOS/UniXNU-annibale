/*
 * UniXNU boot hook for the HackiOS K90 hardware port.
 *
 * Runs after devfs is mounted (IOKit, root filesystem and the NativeUsbDebug
 * T733 channel are up).  Boot arguments select the stages independently so the
 * bring-up can be bisected without rebuilding:
 *   hackios_port=1     both GPU and display
 *   hackios_gpu=1      only adreno8_init() (reads adreno8* arguments itself)
 *   hackios_display=1  only IOMobileFramebuffer / backlight publication
 *   hackios_input=1    annibale_input_init() (also needs touchscreen=2)
 *   hackios_buttons=1  annibale_buttons_init() (also needs buttons=1)
 *   hackios_nfc=1      annibale_nfc_init() (also needs nfc=1)
 *   hackios_haptic=1   annibale_haptic_init()
 *   hackios_torch=1    annibale_torch_init()
 *   hackios_fp=1       annibale_fp_init() (also needs mesa=1)
 *   hackios_smc=1      AnnibaleSMCStart() (AppleSMC service)
 *   hackios_battery=1  AnnibaleBatteryStart() (IOPMPowerSource service)
 */
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <pexpert/pexpert.h>
#include "MiniDrivers.h"

extern "C" void adreno8_init(void);
extern "C" void annibale_input_init(void);
extern "C" void annibale_buttons_init(void);
extern "C" void annibale_nfc_init(void);
extern "C" void annibale_haptic_init(void);
extern "C" void annibale_torch_init(void);
extern "C" void annibale_fp_init(void);
extern "C" bool AnnibaleSMCStart(void);
extern "C" bool AnnibaleBatteryStart(void);

extern "C" void
hackios_port_boot(void)
{
    static bool booted = false;
    uint32_t master = 0, gpu = 0, display = 0, input = 0, buttons = 0, nfc = 0, haptic = 0, torch = 0, fp = 0, smc = 0, battery = 0;
    IOService *root;

    if (booted) {
        return;
    }
    booted = true;
    (void)PE_parse_boot_argn("hackios_port", &master, sizeof(master));
    (void)PE_parse_boot_argn("hackios_gpu", &gpu, sizeof(gpu));
    (void)PE_parse_boot_argn("hackios_display", &display, sizeof(display));
    (void)PE_parse_boot_argn("hackios_input", &input, sizeof(input));
    (void)PE_parse_boot_argn("hackios_buttons", &buttons, sizeof(buttons));
    (void)PE_parse_boot_argn("hackios_nfc", &nfc, sizeof(nfc));
    (void)PE_parse_boot_argn("hackios_haptic", &haptic, sizeof(haptic));
    (void)PE_parse_boot_argn("hackios_torch", &torch, sizeof(torch));
    (void)PE_parse_boot_argn("hackios_fp", &fp, sizeof(fp));
    (void)PE_parse_boot_argn("hackios_smc", &smc, sizeof(smc));
    (void)PE_parse_boot_argn("hackios_battery", &battery, sizeof(battery));
    if (master != 0) {
        gpu = display = 1;
    }
    if (gpu == 0 && display == 0 && input == 0 && buttons == 0 && nfc == 0 && haptic == 0 && torch == 0 && fp == 0 && smc == 0 && battery == 0) {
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
    if (input != 0) {
        annibale_input_init();
    }
    if (buttons != 0) {
        annibale_buttons_init();
    }
    if (nfc != 0) {
        annibale_nfc_init();
    }
    if (haptic != 0) {
        annibale_haptic_init();
    }
    if (torch != 0) {
        annibale_torch_init();
    }
    if (fp != 0) {
        annibale_fp_init();
    }
    if (smc != 0) {
        if (!AnnibaleSMCStart()) {
            IOLog("HackiosPort: AppleSMC start failed\n");
        }
    }
    if (battery != 0) {
        if (!AnnibaleBatteryStart()) {
            IOLog("HackiosPort: AnnibaleBattery start failed\n");
        }
    }
}
