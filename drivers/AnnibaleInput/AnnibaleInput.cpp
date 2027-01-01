// SPDX-License-Identifier: BSD-2-Clause-Patent
// UniXNU native input component for the REDMI K90 (annibale, SM8750).
// Touch and buttons are separate IOHIDDevice services so the stock HID stack can
// match each primary usage independently.
#include "AnnibaleInput.h"
#include "Reports.h"
#include "IOHIDDeviceABI.h"
#include <IOKit/IOBufferMemoryDescriptor.h>
#include <IOKit/IOPlatformExpert.h>
#include <IOKit/IOCatalogue.h>
#include <IOKit/IOLib.h>
#include <IOKit/IOLocks.h>
#include <IOKit/IOWorkLoop.h>
#include <libkern/c++/OSArray.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSString.h>
#include <libkern/c++/OSUnserialize.h>
#include <libkern/libkern.h>
#include <mach/kmod.h>

extern "C" void annibale_input_set_hid_sink(void (*sink)(uint32_t, uint32_t, uint32_t, uint32_t));
extern "C" kmod_info_t g_kernel_kmod_info;
// The compiler's C++ initializer for AnnibaleInput::gMetaClass is kept out of
// __mod_init_func so it runs after IOHIDFamily's own metaclass is available.
extern "C" void annibale_input_metaclass_init(void) __asm("__GLOBAL__sub_I_AnnibaleInput.cpp");

// Keep these values in sync with drivers/HackiosPort/xnu/bsd/sys/annibale_input.h.
enum {
    kEventTouchDown = 1,
    kEventTouchMove = 2,
    kEventTouchUp = 3,
    kEventButtonDown = 4,
    kEventButtonUp = 5,
    kEventTouchFodWake = 6,
};

enum {
    kButtonLock = 1,
    kButtonVolumeUp = 2,
    kButtonVolumeDown = 3,
};

class AnnibaleInput : public IOHIDDevice {
    OSDeclareDefaultStructors(AnnibaleInput)
public:
    enum Kind { kTouch, kButtons };
private:
    Kind kind = kTouch;
    IOWorkLoop *inputLoop = nullptr;
    IOLock *stateLock = nullptr;
    uint8_t active[ANNIBALE_TOUCH_FINGERS] = {};
    uint16_t xs[ANNIBALE_TOUCH_FINGERS] = {};
    uint16_t ys[ANNIBALE_TOUCH_FINGERS] = {};
    uint8_t lift[ANNIBALE_TOUCH_FINGERS] = {};
    uint16_t lift_x[ANNIBALE_TOUCH_FINGERS] = {};
    uint16_t lift_y[ANNIBALE_TOUCH_FINGERS] = {};
    uint8_t buttonMask = 0;
    uint32_t reports = 0;
    uint32_t failed = 0;

    static uint16_t scale(uint32_t value) {
        return (uint16_t)(value > 65535u ? 32767u : (value >> 1));
    }

    IOReturn submit(const uint8_t *bytes, size_t size) {
        IOBufferMemoryDescriptor *buffer =
            IOBufferMemoryDescriptor::withBytes(bytes, size, kIODirectionNone);
        if (!buffer) {
            return kIOReturnNoMemory;
        }
        IOReturn result = handleReport(buffer, kIOHIDReportTypeInput, 0);
        buffer->release();
        reports++;
        if (kind == kTouch && reports <= 8) {
            IOLog("AnnibaleInput: touch report %u size %zu result 0x%x\n",
                reports, size, result);
        }
        if (result != kIOReturnSuccess) {
            failed++;
            if (failed <= 8) {
                IOLog("AnnibaleInput: %s report %u failed: 0x%x\n",
                    kind == kTouch ? "touch" : "buttons", reports, result);
            }
        }
        return result;
    }

    void sendTouchLocked() {
        uint8_t report[ANNIBALE_TOUCH_REPORT_SIZE];
        memset(report, 0, sizeof(report));
        report[0] = 3;
        unsigned count = 0;
        for (unsigned i = 0; i < ANNIBALE_TOUCH_FINGERS; i++) {
            bool down = active[i] != 0;
            if (!down && !lift[i]) {
                continue;
            }
            uint8_t *record = report + 1 + 6 * count;
            record[0] = down ? 3 : 2;
            record[1] = (uint8_t)i;
            uint16_t px = down ? xs[i] : lift_x[i];
            uint16_t py = down ? ys[i] : lift_y[i];
            record[2] = (uint8_t)(px & 0xff);
            record[3] = (uint8_t)(px >> 8);
            record[4] = (uint8_t)(py & 0xff);
            record[5] = (uint8_t)(py >> 8);
            count++;
        }
        report[61] = (uint8_t)count;
        for (unsigned i = 0; i < ANNIBALE_TOUCH_FINGERS; i++) {
            lift[i] = 0;
        }
        if (count != 0) {
            (void)submit(report, sizeof(report));
        }
    }

public:
    void selectKind(Kind value) { kind = value; }

    void postTouch(uint32_t type, uint32_t finger, uint32_t x, uint32_t y) {
        if (!stateLock || kind != kTouch || finger >= ANNIBALE_TOUCH_FINGERS) {
            return;
        }
        if (type != kEventTouchDown && type != kEventTouchMove &&
            type != kEventTouchUp && type != kEventTouchFodWake) {
            return;
        }
        if (type == kEventTouchFodWake) {
            return;
        }
        IOLockLock(stateLock);
        if (type == kEventTouchDown || type == kEventTouchMove) {
            active[finger] = 1;
            xs[finger] = scale(x);
            ys[finger] = scale(y);
            lift[finger] = 0;
        } else {
            if (!active[finger]) {
                IOLockUnlock(stateLock);
                return;
            }
            active[finger] = 0;
            lift[finger] = 1;
            lift_x[finger] = scale(x);
            lift_y[finger] = scale(y);
        }
        sendTouchLocked();
        IOLockUnlock(stateLock);
    }

    void postButton(uint32_t type, uint32_t record) {
        if (!stateLock || kind != kButtons) {
            return;
        }
        uint8_t bit = 0;
        switch (record) {
        case kButtonLock: bit = 1u << 1; break;          /* Power */
        case kButtonVolumeUp: bit = 1u << 2; break;
        case kButtonVolumeDown: bit = 1u << 3; break;
        default: return;
        }
        if (type != kEventButtonDown && type != kEventButtonUp) {
            return;
        }
        IOLockLock(stateLock);
        if (type == kEventButtonDown) {
            buttonMask |= bit;
        } else {
            buttonMask &= (uint8_t)~bit;
        }
        uint8_t report[2] = { 2, buttonMask };
        (void)submit(report, sizeof(report));
        IOLockUnlock(stateLock);
    }

    IOWorkLoop *getWorkLoop() const override { return inputLoop; }

    OSString *newTransportString() const override {
        return OSString::withCString(kind == kTouch ? "SPI" : "SPMI");
    }

    OSString *newProductString() const override {
        return OSString::withCString(kind == kTouch ? "Annibale Goodix Touch" : "Annibale Buttons");
    }

    IOReturn newReportDescriptor(IOMemoryDescriptor **out) const override {
        if (!out) {
            return kIOReturnBadArgument;
        }
        if (kind == kTouch) {
            *out = IOBufferMemoryDescriptor::withBytes(touchDescriptor, sizeof(touchDescriptor),
                kIODirectionNone);
        } else {
            *out = IOBufferMemoryDescriptor::withBytes(buttonsDescriptor, sizeof(buttonsDescriptor),
                kIODirectionNone);
        }
        return *out ? kIOReturnSuccess : kIOReturnNoMemory;
    }

    bool start(IOService *provider) override {
        inputLoop = IOWorkLoop::workLoop();
        if (!inputLoop) {
            return false;
        }
        stateLock = IOLockAlloc();
        if (!stateLock) {
            OSSafeReleaseNULL(inputLoop);
            return false;
        }
        if (!setProperty("HIDDefaultBehavior", true) ||
            !setProperty("Built-In", true)) {
            IOLockFree(stateLock);
            stateLock = nullptr;
            OSSafeReleaseNULL(inputLoop);
            return false;
        }
        if (kind == kTouch) {
            if (!setProperty("DisplayIntegrated", true) ||
                !setProperty("DigitizerCollectionDispatch", true) ||
                !setProperty("PrimaryUsagePage", (unsigned long long)0x0d, 32) ||
                !setProperty("PrimaryUsage", (unsigned long long)0x04, 32)) {
                IOLockFree(stateLock);
                stateLock = nullptr;
                OSSafeReleaseNULL(inputLoop);
                return false;
            }
        } else {
            if (!setProperty("PrimaryUsagePage", (unsigned long long)0x0c, 32) ||
                !setProperty("PrimaryUsage", (unsigned long long)0x01, 32) ||
                !setProperty("IOProbeScore", (unsigned long long)50000, 32)) {
                IOLockFree(stateLock);
                stateLock = nullptr;
                OSSafeReleaseNULL(inputLoop);
                return false;
            }
        }
        if (!IOHIDDevice::start(provider)) {
            IOLockFree(stateLock);
            stateLock = nullptr;
            OSSafeReleaseNULL(inputLoop);
            return false;
        }
        IOLog("AnnibaleInput: %s HID device published\n", kind == kTouch ? "touch" : "buttons");
        return true;
    }

    void stop(IOService *provider) override {
        IOHIDDevice::stop(provider);
        if (stateLock) {
            IOLockFree(stateLock);
            stateLock = nullptr;
        }
    }

    void free() override {
        if (stateLock) {
            IOLockFree(stateLock);
            stateLock = nullptr;
        }
        OSSafeReleaseNULL(inputLoop);
        IOHIDDevice::free();
    }
};

OSDefineMetaClassAndStructors(AnnibaleInput, IOHIDDevice)

static AnnibaleInput *gTouchDevice;
static AnnibaleInput *gButtonsDevice;

static void annibale_input_sink(uint32_t type, uint32_t finger, uint32_t x, uint32_t y) {
    if (type == kEventButtonDown || type == kEventButtonUp) {
        AnnibaleInput *device = __atomic_load_n(&gButtonsDevice, __ATOMIC_ACQUIRE);
        if (device) {
            device->postButton(type, finger);
        }
        return;
    }
    if (type == kEventTouchDown || type == kEventTouchMove || type == kEventTouchUp) {
        AnnibaleInput *device = __atomic_load_n(&gTouchDevice, __ATOMIC_ACQUIRE);
        if (device) {
            device->postTouch(type, finger, x, y);
        }
    }
}

static bool installEventPersonality(AnnibaleInput::Kind kind) {
    static const char touchXml[] =
        "<array><dict>"
        "<key>IOClass</key><string>IOHIDEventDriver</string>"
        "<key>IOProviderClass</key><string>IOHIDInterface</string>"
        "<key>CFBundleIdentifier</key><string>com.apple.iokit.IOHIDFamily</string>"
        "<key>HIDDefaultBehavior</key><string></string>"
        "<key>Transport</key><string>SPI</string>"
        "<key>IOPropertyMatch</key><dict>"
        "<key>Product</key><string>Annibale Goodix Touch</string></dict>"
        "<key>DeviceUsagePairs</key><array><dict>"
        "<key>DeviceUsagePage</key><integer>13</integer>"
        "<key>DeviceUsage</key><integer>4</integer></dict></array>"
        "<key>PrimaryUsagePage</key><integer>13</integer>"
        "<key>PrimaryUsage</key><integer>4</integer>"
        "<key>Built-In</key><true/>"
        "<key>DisplayIntegrated</key><true/>"
        "<key>DigitizerCollectionDispatch</key><true/>"
        "</dict></array>";
    static const char buttonsXml[] =
        "<array><dict>"
        "<key>IOClass</key><string>IOHIDEventDriver</string>"
        "<key>IOProviderClass</key><string>IOHIDInterface</string>"
        "<key>CFBundleIdentifier</key><string>com.apple.iokit.IOHIDFamily</string>"
        "<key>HIDDefaultBehavior</key><string></string>"
        "<key>IOPropertyMatch</key><dict>"
        "<key>Product</key><string>Annibale Buttons</string></dict>"
        "<key>DeviceUsagePairs</key><array><dict>"
        "<key>DeviceUsagePage</key><integer>12</integer>"
        "<key>DeviceUsage</key><integer>1</integer></dict></array>"
        "<key>PrimaryUsagePage</key><integer>12</integer>"
        "<key>PrimaryUsage</key><integer>1</integer>"
        "<key>Built-In</key><true/>"
        "</dict></array>";
    OSObject *object = OSUnserializeXML(kind == AnnibaleInput::kTouch ? touchXml : buttonsXml);
    OSArray *personalities = OSDynamicCast(OSArray, object);
    bool ok = personalities && gIOCatalogue && gIOCatalogue->addDrivers(personalities, false);
    OSSafeReleaseNULL(object);
    if (!ok) {
        IOLog("AnnibaleInput: %s IOHIDEventDriver personality install failed\n",
            kind == AnnibaleInput::kTouch ? "touch" : "buttons");
    }
    return ok;
}

static AnnibaleInput *makeDevice(AnnibaleInput::Kind kind) {
    IOService *provider = IOService::getResourceService();
    if (!provider) {
        provider = IOService::getPlatform();
    }
    if (!provider) {
        return nullptr;
    }
    AnnibaleInput *device = new AnnibaleInput;
    if (!device) {
        return nullptr;
    }
    device->selectKind(kind);
    if (!device->init()) {
        device->release();
        return nullptr;
    }
    if (!installEventPersonality(kind)) {
        device->release();
        return nullptr;
    }
    if (!device->attach(provider)) {
        device->release();
        return nullptr;
    }
    if (!device->start(provider)) {
        device->detach(provider);
        device->release();
        return nullptr;
    }
    return device;
}

static bool annibale_input_register_class(void) {
    void *handle = OSMetaClass::preModLoad(g_kernel_kmod_info.name);
    if (!handle) {
        IOLog("AnnibaleInput: metaclass preModLoad failed\n");
        return false;
    }
    annibale_input_metaclass_init();
    OSReturn status = OSMetaClass::postModLoad(handle);
    if (status != kOSReturnSuccess) {
        IOLog("AnnibaleInput: metaclass postModLoad failed: %d\n", (int)status);
        return false;
    }
    return true;
}

bool annibale_input_hid_start(uint32_t flags) {
    bool touch = (flags & ANNIBALE_INPUT_HID_TOUCH) != 0;
    bool buttons = (flags & ANNIBALE_INPUT_HID_BUTTONS) != 0;

    if (!touch && !buttons) {
        return false;
    }
    if (!gTouchDevice && !gButtonsDevice) {
        if (!annibale_input_register_class()) {
            return false;
        }
    }

    if (touch && !gTouchDevice) {
        AnnibaleInput *device = makeDevice(AnnibaleInput::kTouch);
        if (device) {
            __atomic_store_n(&gTouchDevice, device, __ATOMIC_RELEASE);
        } else {
            IOLog("AnnibaleInput: touch HID device start failed\n");
        }
    }
    if (buttons && !gButtonsDevice) {
        AnnibaleInput *device = makeDevice(AnnibaleInput::kButtons);
        if (device) {
            __atomic_store_n(&gButtonsDevice, device, __ATOMIC_RELEASE);
        } else {
            IOLog("AnnibaleInput: buttons HID device start failed\n");
        }
    }
    bool touchReady = !touch || __atomic_load_n(&gTouchDevice, __ATOMIC_ACQUIRE) != nullptr;
    bool buttonsReady = !buttons || __atomic_load_n(&gButtonsDevice, __ATOMIC_ACQUIRE) != nullptr;
    if (touchReady && buttonsReady) {
        annibale_input_set_hid_sink(annibale_input_sink);
        IOLog("AnnibaleInput: HID sink installed\n");
        return true;
    }
    return false;
}
