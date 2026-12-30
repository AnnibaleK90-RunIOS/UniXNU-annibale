/* Reference source: https://github.com/xyyyds0106/ios-vermeer-lab
 * Revision: d68e05df683f863f054b0f9c063c54d2b1342b2a
 * Reference files: xnu/vermeer/vermeer_debug.c and vermeer_log_ring.h
 * All Rights Reserved by the original authors for upstream-derived code.
 * No explicit upstream license grant was found. See NOTICE for provenance.
 */
/* The console ring retains output before USB starts and across cable changes.
 * Writers never wait, allocate memory, or call a console routine. USB owns its
 * read position; ring replacement and failed writer acquisition have separate
 * byte counters. The host saves the complete received stream to disk.
 */
#include "native_usb_log.h"
#include <machine/atomic.h>
#include <sys/types.h>
#include <vm/pmap.h>

extern vm_offset_t ml_io_map(vm_offset_t, vm_size_t);

#if 1
#ifndef NATIVE_USB_LOG_BYTES
#define NATIVE_USB_LOG_BYTES (128U * 1024U)
#endif
static char log_bytes[NATIVE_USB_LOG_BYTES];
static void native_crashlog_append_raw(const char *data, unsigned size);
static uint64_t total;
static uint32_t _Atomic writer;
static uint64_t _Atomic dropped;
static uint64_t _Atomic published;

void native_usb_log_append(const char *data, int size)
{
    if (!data || size <= 0) {
        return;
    }
    if (!os_atomic_cmpxchg(&writer, 0, 1, acquire)) {
        /* Console writers run on several CPUs during boot. A single lost line can hide the
         * failure that matters, so yield briefly for the current writer before dropping. */
        bool acquired = false;
        for (unsigned spin = 0; spin < 200000; ++spin) {
            if (os_atomic_cmpxchg(&writer, 0, 1, acquire)) { acquired = true; break; }
            __asm__ volatile ("yield" ::: "memory");
        }
        if (!acquired) {
            os_atomic_add(&dropped, (uint64_t)size, relaxed);
            return;
        }
    }

    for (int index = 0; index < size; ++index) {
        log_bytes[total % NATIVE_USB_LOG_BYTES] = data[index];
        ++total;
    }
    os_atomic_store(&published, total, release);
    native_crashlog_append_raw(data, (unsigned)size);
    os_atomic_store(&writer, 0, release);
}

unsigned native_usb_log_copy(uint64_t *position, char *out, unsigned capacity)
{
    if (!os_atomic_cmpxchg(&writer, 0, 1, acquire)) {
        return 0;
    }

    uint64_t first = total > NATIVE_USB_LOG_BYTES ? total - NATIVE_USB_LOG_BYTES : 0;
    if (*position < first || *position > total) {
        *position = first;
    }
    unsigned count = total - *position < capacity ? (unsigned)(total - *position) : capacity;
    for (unsigned index = 0; index < count; ++index) {
        out[index] = log_bytes[(*position + index) % NATIVE_USB_LOG_BYTES];
    }
    *position += count;
    os_atomic_store(&writer, 0, release);
    return count;
}

uint64_t native_usb_log_total(void)
{
    return os_atomic_load(&published, acquire);
}

uint64_t native_usb_log_dropped(void)
{
    return os_atomic_load(&dropped, relaxed);
}

uint64_t native_usb_log_overwritten(void)
{
    uint64_t count = native_usb_log_total();
    return count > NATIVE_USB_LOG_BYTES ? count - NATIVE_USB_LOG_BYTES : 0;
}
#endif

/* Fixed DRAM crash ring inside the tail of the boot splash region (unused by the
 * visible framebuffer). UEFI reads the same physical address on the next boot. */
#define CRASH_PA     0xA3500000ULL
#define CRASH_SIZE   0x40000U
#define CRASH_MAGIC  0x554E5843U  /* "UNXC" */
#define CRASH_HDR    64U
#define CRASH_RECORD_OFF  (CRASH_SIZE - 0x1000U)
#define CRASH_RECORD_MAGIC 0x50414E43U /* "CNAP" */
typedef struct {
    volatile uint32_t magic;
    volatile uint32_t version;
    volatile uint32_t flags;
    volatile uint32_t write_pos;
    volatile uint64_t total;
    volatile uint64_t panic_caller;
    volatile uint64_t reserved;
} crash_hdr_t;
static crash_hdr_t *gCrash;
static volatile uint32_t *gSpmiCore, *gSpmiCnfg, *gSpmiObsrv, *gSpmiWrite;
static uint32_t _Atomic gCrashLock;

static void native_crashlog_ensure(void)
{
    if (gCrash) return;
    vm_offset_t va = ml_io_map(CRASH_PA, CRASH_SIZE);
    if (!va) return;
    gCrash = (crash_hdr_t *)va;
    if (gCrash->magic != CRASH_MAGIC) {
        gCrash->version = 1;
        gCrash->flags = 0;
        gCrash->write_pos = 0;
        gCrash->total = 0;
        gCrash->panic_caller = 0;
        ((volatile uint32_t *)((volatile char *)gCrash + CRASH_RECORD_OFF))[0] = 0;
        gCrash->magic = CRASH_MAGIC;
    }
    gSpmiCore = (volatile uint32_t *)ml_io_map(0x0c400000ULL, 0x4000);
    gSpmiCnfg = (volatile uint32_t *)ml_io_map(0x0c42d000ULL, 0x4000);
    gSpmiObsrv = (volatile uint32_t *)ml_io_map(0x0c440000ULL, 0x8000);
    gSpmiWrite = (volatile uint32_t *)ml_io_map(0x0c500000ULL, 0x400000);
}

void native_crashlog_init(void)
{
    native_crashlog_ensure();
}

static void native_crashlog_append_raw(const char *data, unsigned size)
{
    native_crashlog_ensure();
    if (!gCrash || !data || !size) return;
    if (os_atomic_cmpxchg(&gCrashLock, 0, 1, acquire) == 0) return;
    uint64_t total = gCrash->total;
    unsigned cap = CRASH_RECORD_OFF - CRASH_HDR;
    unsigned pos = (unsigned)(total % cap);
    for (unsigned i = 0; i < size; i++) {
        unsigned p = pos + i;
        if (p >= cap) p -= cap;
        ((volatile char *)(gCrash) + CRASH_HDR)[p] = data[i];
    }
    total += size;
    gCrash->write_pos = (uint32_t)(total % cap);
    gCrash->total = total;
    os_atomic_store(&gCrashLock, 0, release);
}

static void crashlog_clean_to_poc(const void *base, unsigned size)
{
    uintptr_t begin = (uintptr_t)base & ~(uintptr_t)63U;
    uintptr_t end = (uintptr_t)base + size;
    for (uintptr_t line = begin; line < end; line += 64U) {
        __asm__ volatile ("dc cvac, %0" :: "r" (line) : "memory");
    }
    __asm__ volatile ("dsb sy" ::: "memory");
}

void native_crashlog_record_panic(const char *message, unsigned long caller)
{
    native_crashlog_ensure();
    if (!gCrash) return;
    typedef struct {
        volatile uint32_t magic;
        volatile uint32_t length;
        volatile uint64_t caller;
        volatile char message[512];
    } crash_panic_record_t;
    crash_panic_record_t *r = (crash_panic_record_t *)((volatile char *)gCrash + CRASH_RECORD_OFF);
    unsigned n = 0;
    if (message) {
        while (n < sizeof(r->message) - 1 && message[n]) n++;
    }
    r->magic = 0;
    for (unsigned i = 0; i < n; i++) r->message[i] = message[i];
    r->message[n] = 0;
    r->length = n;
    r->caller = caller;
    r->magic = CRASH_RECORD_MAGIC;
    __asm__ volatile ("dsb sy" ::: "memory");
}

void native_crashlog_mark_panic(unsigned long caller)
{
    native_crashlog_ensure();
    if (!gCrash) return;
    static const char mark[] = "\n=== UNIXNU KERNEL PANIC ===\n";
    native_crashlog_append_raw(mark, sizeof(mark) - 1);
    gCrash->panic_caller = caller;
    gCrash->flags |= 1u;
}

static int spmi_read_reg(unsigned ch, unsigned reg, unsigned char *out)
{
    if (!gSpmiObsrv) return 0;
    volatile uint32_t *base = gSpmiObsrv + (ch * 0x20) / 4;
    base[0] = (13u << 27) | ((reg & 0xffu) << 4);
    uint32_t status = 0;
    for (int i = 0; i < 4000; i++) { status = base[2]; if (status & 1u) break; }
    if (!(status & 1u) || (status & 0x0eu)) return 0;
    out[0] = (unsigned char)(base[6] & 0xffu);
    return 1;
}

static int write_fastboot_reason(void)
{
    if (!gSpmiCore || !gSpmiCnfg || !gSpmiObsrv || !gSpmiWrite) return 0;
    if (gSpmiCore[0] < 0x70000000u) return 0;
    uint32_t channels = gSpmiCore[1] & 0x7ffu;
    if (!channels || channels > 1024) channels = 1024;
    for (uint32_t n = 0; n < channels; n++) {
        uint32_t map = gSpmiCore[(0x2000/4) + n];
        if (((map >> 8) & 0xfffu) != 0x071u) continue;
        if ((gSpmiCnfg[n] & 7u) != 0) continue;
        unsigned char orig = 0, rb = 0;
        if (!spmi_read_reg(n, 0x48, &orig)) return 0;
        volatile uint32_t *wb = gSpmiWrite + (0x1000/4) * n;
        wb[4] = (uint32_t)((orig & 1u) | 4u);
        wb[0] = 0x48u << 4;
        uint32_t status = 0;
        for (int i = 0; i < 4000; i++) { status = wb[2]; if (status & 1u) break; }
        if (!(status & 1u) || (status & 0x0eu)) return 0;
        return spmi_read_reg(n, 0x48, &rb) && rb == (unsigned char)((orig & 1u) | 4u);
    }
    return 0;
}

void native_crashlog_panic_reset(void)
{
    native_crashlog_ensure();
    static const char end[] = "\n=== UNIXNU PANIC END ===\n";
    native_crashlog_append_raw(end, sizeof(end) - 1);
    if (gCrash) gCrash->flags |= 2u;
    if (gCrash) crashlog_clean_to_poc(gCrash, CRASH_SIZE);
    __asm__ volatile ("dsb sy" ::: "memory");
    /* Make the reset land in LK fastboot even when UEFI did not leave a reason behind. */
    int fastboot_reason = write_fastboot_reason();
    if (gCrash) gCrash->flags |= fastboot_reason ? 8u : 4u;
    native_crashlog_append_raw("UNIXNU RESET FASTBOOT\n", 22);
    __asm__ volatile ("dsb sy" ::: "memory");
    register uint64_t x0 __asm__("x0") = 0x84000009ULL;
    __asm__ volatile ("smc #0" : "+r"(x0)
                      : : "x1","x2","x3","x4","x5","x6","x7","x8","x9","x10","x11","x12","x13","x14","x15","x16","x17","memory");
    x0 = 0x84000009ULL;
    __asm__ volatile ("hvc #0" : "+r"(x0)
                      : : "x1","x2","x3","x4","x5","x6","x7","x8","x9","x10","x11","x12","x13","x14","x15","x16","x17","memory");
    for (;;) { __asm__ volatile ("wfi"); }
}
