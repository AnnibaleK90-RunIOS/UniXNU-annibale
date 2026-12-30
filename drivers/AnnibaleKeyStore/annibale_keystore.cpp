// SPDX-License-Identifier: BSD-2-Clause-Patent
// REDMI K90 (annibale) board glue for unmodified upstream AppleKeyStoreState
// (NativeKeyStoreEvents.cpp). With aks=1 this publishes the AppleKeyStore
// service and answers libaks / MobileKeyBag state queries (unlocked, software
// key wrapping derived from /chosen/unique-chip-id; not hardware data
// protection).
#include <IOKit/IODeviceTreeSupport.h>
#include <IOKit/IOLib.h>
#include <IOKit/IOService.h>
#include <libkern/c++/OSData.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSSymbol.h>
#include <mach/kmod.h>
#include <pexpert/pexpert.h>
#include <string.h>

extern "C" kmod_info_t g_kernel_kmod_info;
extern "C" void annibale_keyevents_static_init(void) __asm__("__GLOBAL__sub_I_NativeKeyStoreEvents.cpp");
extern "C" IOService *native_keyevents_allocate(void);
extern "C" int native_aks_per_user_not_found(void);
extern "C" int native_aks_soft_screen_lock(void);

extern "C" {
volatile uint32_t annibale_keyevents_stage = 0;
volatile uint32_t annibale_keyevents_refused_opens = 0;
volatile int annibale_keyevents_status = -1;
volatile uint64_t annibale_keyevents_service = 0;
volatile uint32_t annibale_aks_opens = 0;
volatile uint32_t annibale_aks_calls = 0;

void native_keyevents_open_refused(void) {
  __atomic_fetch_add(&annibale_keyevents_refused_opens, 1U, __ATOMIC_RELAXED);
}

bool native_aks_state_enabled(void) {
  static int cached = -1;
  if (cached < 0) {
    unsigned value = 0;
    cached = (PE_parse_boot_argn("aks", &value, sizeof(value)) && value == 1) ? 1 : 0;
  }
  return cached == 1;
}

int native_aks_per_user_not_found(void) { return -1; }
int native_aks_soft_screen_lock(void) { return -1; }

uint32_t native_aks_lock_state(void) {
  static int cached = -1;
  if (cached < 0) {
    unsigned value = 0;
    if (!PE_parse_boot_argn("aks-sls", &value, sizeof(value)) || value > 7) {
      value = 0;
    }
    cached = static_cast<int>(value);
  }
  return static_cast<uint32_t>(cached);
}

size_t native_aks_device_id(uint8_t *out, size_t capacity) {
  if (!out || capacity < 8) return 0;
  static const uint8_t fallback[16] = {
    'a','n','n','i','b','a','l','e','-','k','9','0','-','a','k','s'
  };
  size_t n = 0;
  IORegistryEntry *chosen = IORegistryEntry::fromPath("/chosen", gIODTPlane);
  OSData *id = chosen ? OSDynamicCast(OSData, chosen->getProperty("unique-chip-id")) : nullptr;
  if (id && id->getLength() >= 8 && id->getLength() <= capacity) {
    const uint8_t *bytes = static_cast<const uint8_t *>(id->getBytesNoCopy());
    bool nonzero = false;
    for (unsigned i = 0; i < id->getLength(); ++i) {
      out[i] = bytes[i];
      nonzero |= (bytes[i] != 0);
    }
    if (nonzero) n = id->getLength();
  }
  OSSafeReleaseNULL(chosen);
  if (n == 0) {
    memcpy(out, fallback, sizeof(fallback));
    n = sizeof(fallback);
  }
  return n;
}

void native_aks_opened(void) {
  const uint32_t opens = __atomic_fetch_add(&annibale_aks_opens, 1U, __ATOMIC_RELAXED) + 1U;
  if (opens <= 4) {
    IOLog("[ANNIBALE aks] AppleKeyStore user client opened (%u)\n", opens);
  }
}

void native_aks_call(uint32_t selector, int32_t result) {
  const uint32_t calls = __atomic_fetch_add(&annibale_aks_calls, 1U, __ATOMIC_RELAXED) + 1U;
  if (result != 0 && calls <= 32) {
    IOLog("[ANNIBALE aks] selector=%u rc=0x%x (calls=%u)\n", selector,
          static_cast<unsigned>(result), calls);
  }
}

void native_aks_call_detail(uint32_t selector, uint32_t scalar_in_count,
                            uint64_t scalar_in0, int32_t result) {
  const uint32_t calls = __atomic_fetch_add(&annibale_aks_calls, 1U, __ATOMIC_RELAXED) + 1U;
  if (result != 0 && calls <= 32) {
    IOLog("[ANNIBALE aks] selector=%u in=%u/0x%llx rc=0x%x (calls=%u)\n", selector,
          scalar_in_count, (unsigned long long)scalar_in0,
          static_cast<unsigned>(result), calls);
  }
}

void annibale_keystore_probe(void) {
  if (annibale_keyevents_stage != 0) {
    return;
  }
  annibale_keyevents_stage = 1;
  annibale_keyevents_status = kIOReturnNotPermitted;
  if (!native_aks_state_enabled()) {
    IOLog("[ANNIBALE aks] skipped (aks=%u)\n", unsigned(native_aks_state_enabled()));
    return;
  }

  const OSSymbol *name = OSSymbol::withCString("AppleKeyStore");
  const bool absent = name && !OSMetaClass::getMetaClassWithName(name);
  OSSafeReleaseNULL(name);
  if (!absent) {
    IOLog("[ANNIBALE aks] AppleKeyStore metaclass already present\n");
    return;
  }

  IOService *provider = IOService::getResourceService();
  if (!provider) {
    IOLog("[ANNIBALE aks] IOResources missing\n");
    return;
  }

  void *handle = OSMetaClass::preModLoad(g_kernel_kmod_info.name);
  if (!handle) {
    IOLog("[ANNIBALE aks] preModLoad failed\n");
    return;
  }
  annibale_keyevents_static_init();
  annibale_keyevents_status = OSMetaClass::postModLoad(handle);
  if (annibale_keyevents_status != kOSReturnSuccess) {
    IOLog("[ANNIBALE aks] postModLoad failed status=%d\n", annibale_keyevents_status);
    return;
  }

  annibale_keyevents_stage = 2;
  IOService *service = native_keyevents_allocate();
  const bool initialized = service && service->init();
  const bool attached = initialized && service->attach(provider);
  const bool started = attached && service->start(provider);
  if (!started) {
    if (attached) service->detach(provider);
    OSSafeReleaseNULL(service);
    annibale_keyevents_status = kIOReturnError;
    IOLog("[ANNIBALE aks] AppleKeyStore start failed\n");
    return;
  }

  annibale_keyevents_service = reinterpret_cast<uintptr_t>(service);
  annibale_keyevents_status = kIOReturnSuccess;
  annibale_keyevents_stage = 3;
  IOLog("[ANNIBALE aks] AppleKeyStore published (aks=%u sls=%u)\n",
        unsigned(native_aks_state_enabled()), native_aks_lock_state());
}
}
