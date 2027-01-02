/* hardware-unverified. Call only with platform-owned PMK8550 SDAM accessors. */
typedef int (*sdam_write)(unsigned, unsigned char);
typedef int (*sdam_read)(unsigned, unsigned char *);

int k90_reboot_fastboot(sdam_write write_byte, sdam_read read_byte)
{
    unsigned char flag = 0;
    if (!write_byte || !read_byte || write_byte(0x48, 2) ||
        read_byte(0x48, &flag) || flag != 2)
        return -1;
    register unsigned long fid __asm__("x0") = 0x84000009UL;
    __asm__ volatile("dsb sy\n\tsmc #0" : "+r"(fid) : : "x1", "x2", "x3", "memory");
    return -2;
}

/* Only after the monitor handshake, with a reserved coherent 4 KiB page. */
int k90_panic_notify(unsigned *page, const char *log, unsigned length)
{
    if (!page || !log || !length || length > 4088 ||
        __atomic_load_n(page, __ATOMIC_ACQUIRE) != 0x4b393052U)
        return -1;
    for (unsigned i = 0; i < length; i++)
        ((char *)(page + 2))[i] = log[i];
    __atomic_store_n(page + 1, length, __ATOMIC_RELEASE);
    register unsigned long result __asm__("x0") = 0;
    __asm__ volatile("hvc #0x4b90" : "+r"(result) : : "memory");
    return (int)result;
}
