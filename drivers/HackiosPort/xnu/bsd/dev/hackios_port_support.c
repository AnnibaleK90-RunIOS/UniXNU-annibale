/*
 * Small UniXNU compatibility layer for the HackiOS K90 hardware port.
 *
 * The HackiOS drivers expect a handful of helpers that live in other parts of
 * its tree (loader_return.c, annibale_input.c, the QSEE TZ driver, the board
 * GIC extensions, sysctl and sensors).  Only the pieces the GPU/display bring-up
 * pulls in are supplied here; the hardware implementations are ported in their
 * own files as the port advances.
 */
#include <kern/clock.h>
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/sysctl.h>
#include <mach/mach_types.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <sys/annibale_rest.h>
#include <sys/annibale_sensors.h>
#include <sys/annibale_input.h>
#include <sys/annibale_spmi_adc5.h>
#include <sys/annibale_jpeg.h>
#include <sys/annibale_qrtr.h>
#include "annibale/annibale_qtee.h"

extern int vprintf(const char *fmt, va_list ap);

/* HackiOS loader state, consumed by the display recording path and adreno8. */
uint64_t loader_recording[3];
uint64_t loader_sound[3];
uint64_t loader_stub_slot[4];

void
loader_log_line(const char *line)
{
	if (line != NULL) {
		printf("%s", line);
	}
}

void
loader_return(void)
{
	printf("hackios-port: loader_return() is not available on UniXNU\n");
}

void
loader_set_scanout_mode(uint64_t pa, uint32_t width, uint32_t height, uint32_t stride, uint32_t format)
{
	(void)pa;
	(void)width;
	(void)height;
	(void)stride;
	(void)format;
}

void
loader_set_scanout_pa(uint64_t pa)
{
	(void)pa;
}

/* HackiOS prints through annibale_tl() with a 320 byte line buffer. */
bool
annibale_soc_sleep_hud(struct annibale_sleep_hud *out)
{
	if (out != NULL) {
		memset(out, 0, sizeof(*out));
	}
	return false;
}

bool
ml_cpu_idle_time(int cpu_id, uint64_t *idle)
{
	(void)cpu_id;
	(void)idle;
	return false;
}

/*
 * HackiOS GICv3 SPI helpers map onto UniXNU's ArmCpu SPI routing.  The handler
 * signature differs (ArmCpu passes only the context), so keep a small table and
 * hand the original context + INTID back through a trampoline.
 */
#define HACKIOS_GIC_SLOTS 64
struct hackios_gic_slot {
	void (*handler)(void *context, uint32_t intid);
	void *context;
	uint32_t intid;
	volatile uint32_t in_use;
};
static struct hackios_gic_slot hackios_gic_slots[HACKIOS_GIC_SLOTS];

extern int armcpu_spi_attach(uint32_t intid, bool edge, void (*handler)(void *), void *context,
    uint32_t *readback, uint64_t *router);
extern int armcpu_spi_mask(uint32_t intid, bool masked);

static void
hackios_gic_trampoline(void *arg)
{
	struct hackios_gic_slot *slot = arg;

	if (slot != NULL && slot->handler != NULL) {
		slot->handler(slot->context, slot->intid);
	}
}

kern_return_t
gic_v3_spi_attach(uint32_t intid, bool edge, void (*handler)(void *context, uint32_t intid), void *context)
{
	unsigned i;
	struct hackios_gic_slot *slot = NULL;
	int result;

	if (handler == NULL) {
		return KERN_INVALID_ARGUMENT;
	}
	for (i = 0; i < HACKIOS_GIC_SLOTS; i++) {
		if (__atomic_load_n(&hackios_gic_slots[i].in_use, __ATOMIC_ACQUIRE) == 0) {
			slot = &hackios_gic_slots[i];
			break;
		}
	}
	if (slot == NULL) {
		return KERN_RESOURCE_SHORTAGE;
	}
	slot->handler = handler;
	slot->context = context;
	slot->intid = intid;
	__atomic_store_n(&slot->in_use, 1, __ATOMIC_RELEASE);
	result = armcpu_spi_attach(intid, edge, hackios_gic_trampoline, slot, NULL, NULL);
	if (result != 0) {
		__atomic_store_n(&slot->in_use, 0, __ATOMIC_RELEASE);
		return KERN_FAILURE;
	}
	return KERN_SUCCESS;
}

void
gic_v3_spi_mask(uint32_t intid)
{
	(void)armcpu_spi_mask(intid, true);
}

void
gic_v3_spi_unmask(uint32_t intid)
{
	(void)armcpu_spi_mask(intid, false);
}

void
gic_v3_spi_forget(uint32_t intid)
{
	(void)armcpu_spi_mask(intid, true);
}

bool
gic_v3_spi_state(uint32_t intid, unsigned *enabled, unsigned *pending)
{
	(void)intid;
	if (enabled != NULL) {
		*enabled = 0;
	}
	if (pending != NULL) {
		*pending = 0;
	}
	return false;
}

int
gic_v3_spi_route_report(uint32_t intid, const char *label, char *text, unsigned size)
{
	(void)intid;
	(void)label;
	(void)text;
	(void)size;
	return -1;
}

/* Qualcomm SCM interrupted-call wait queue, ported from annibale_scm_waitq.inc. */
#define SCM_WAITQ_SLEEP         2
#define SCM_WAITQ_WAKE          3
#define SCM_WAITQ_ACK           SCM_CALL(0x24, 1)
#define SCM_WAITQ_RESUME        SCM_CALL(0x24, 2)
#define SCM_WAITQ_GET           SCM_CALL(0x24, 3)
#define SCM_FAST                (1ULL << 31)
#define SCM_WAITQ_MS            5000
#define SCM_64                  (1ULL << 30)
#define SCM_SIP                 (2ULL << 24)
#define SCM_CALL(svc, cmd)      ((uint64_t)(svc) << 8 | (cmd))

static uint64_t scm_woken[8];

static void
scm_waitq_woken(uint32_t queue)
{
	for (unsigned i = 0; i < sizeof(scm_woken) / sizeof(scm_woken[0]); i++) {
		uint64_t zero = 0;
		if (__atomic_compare_exchange_n(&scm_woken[i], &zero, (uint64_t)queue + 1, false,
		    __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST)) {
			return;
		}
	}
}

static bool
scm_waitq_ask(void)
{
	uint64_t more;

	do {
		register uint64_t x0 __asm__("x0") = SCM_WAITQ_GET | SCM_SIP | SCM_64 | SCM_FAST;
		register uint64_t x1 __asm__("x1") = 0;
		register uint64_t x2 __asm__("x2") = 0;
		register uint64_t x3 __asm__("x3") = 0;

		__asm__ volatile("smc #0" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3) :
		    : "x4", "x5", "x6", "x7", "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17", "memory");
		if (x0 != 0) {
			return false;
		}
		more = x3;
		if (x2 == 0) {
			break;
		}
		scm_waitq_woken((uint32_t)x1);
	} while (more != 0);
	return true;
}

static bool
scm_waitq_wait(uint32_t queue)
{
	for (unsigned ms = 0; ms < SCM_WAITQ_MS && scm_waitq_ask(); ms++) {
		for (unsigned i = 0; i < sizeof(scm_woken) / sizeof(scm_woken[0]); i++) {
			uint64_t expect = (uint64_t)queue + 1;
			if (__atomic_compare_exchange_n(&scm_woken[i], &expect, 0, false,
			    __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST)) {
				printf("annibale-tz: a call slept %u ms on queue %#x\n", ms, queue);
				return true;
			}
		}
		delay_for_interval(1, NSEC_PER_MSEC);
	}
	printf("annibale-tz: a call sleeps on queue %#x and is not woken\n", queue);
	return false;
}

bool
annibale_scm_waitq(int64_t answer, uint64_t queue, uint64_t *function)
{
	if (answer == SCM_WAITQ_WAKE) {
		scm_waitq_woken((uint32_t)queue);
		*function = SCM_WAITQ_ACK | SCM_SIP | SCM_64;
		return true;
	}
	if (answer == SCM_WAITQ_SLEEP && scm_waitq_wait((uint32_t)queue)) {
		*function = SCM_WAITQ_RESUME | SCM_SIP | SCM_64;
		return true;
	}
	return false;
}

/* Platform identity: this kernel only runs on the Redmi K90 (annibale). */
void
annibale_busy(enum annibale_busy who, bool busy)
{
	(void)who;
	(void)busy;
}

void
annibale_display_busy(bool busy)
{
	(void)busy;
}

void
annibale_panel_power(bool on)
{
	(void)on;
}

bool
annibale_battery_power_hud(void *out, uint32_t out_size)
{
	(void)out;
	(void)out_size;
	return false;
}

void
annibale_cpufreq_stats(uint32_t mhz[2], int32_t tenths[2])
{
	if (mhz != NULL) {
		mhz[0] = mhz[1] = 0;
	}
	if (tenths != NULL) {
		tenths[0] = tenths[1] = -10000;
	}
}

bool
annibale_gpu_temperature(int32_t *tenths)
{
	if (tenths != NULL) {
		*tenths = -10000;
	}
	return false;
}

uint64_t
annibale_cpufreq_touched(void)
{
	return 0;
}

void
annibale_cpufreq_hud_state(uint32_t *cap_mask, bool *fast_parked)
{
	if (cap_mask != NULL) {
		*cap_mask = 0;
	}
	if (fast_parked != NULL) {
		*fast_parked = false;
	}
}

bool
annibale_perfctl_gpu_interactive_active(uint64_t now)
{
	(void)now;
	return false;
}

bool
annibale_jpeg_is_enabled(void)
{
	return false;
}

uint32_t
annibale_jpeg_submit_job(uint32_t selector, struct applejpeg_encode_ext *io_payload,
    uint32_t struct_size, uint32_t timeout_ms)
{
	(void)selector;
	(void)io_payload;
	(void)struct_size;
	(void)timeout_ms;
	return 0;
}

bool
annibale_camera_smmu_bank_retained(uint32_t bank)
{
	(void)bank;
	return false;
}

/* arm64 __udivti3: divide two unsigned 128-bit values without using division. */
__uint128_t
__udivti3(__uint128_t numerator, __uint128_t denominator)
{
	__uint128_t quotient = 0, remainder = 0;

	if (denominator == 0) {
		return 0;
	}
	for (int bit = 127; bit >= 0; bit--) {
		remainder = (remainder << 1) | ((numerator >> bit) & 1);
		if (remainder >= denominator) {
			remainder -= denominator;
			quotient |= ((__uint128_t)1 << bit);
		}
	}
	return quotient;
}

/* AnnibaleBattery.cpp publishes these readings through IOKit; the state
 * machine is already ported, the service layer comes with the battery port. */
void
AnnibaleBatteryReport(const void *state, unsigned size)
{
	(void)state;
	(void)size;
}

uint64_t
annibale_rest_deadline(uint32_t ms, uint32_t off_ms)
{
	AbsoluteTime deadline;

	(void)off_ms;
	clock_interval_to_deadline(ms, NSEC_PER_MSEC, &deadline);
	return deadline;
}

bool
loader_return_quiescing(void)
{
	return false;
}

/* Input/touch path: these parts of the HackiOS tree (cpufreq, fingerprint,
 * USB, Wi-Fi, storage, bt probe, virtio input) are ported in later stages. */
void annibale_cpufreq_touch(void) { }
bool annibale_panel_is_off(void) { return false; }
void annibale_touch_stacks(void) { }
bool annibale_usb_host_attached(uint32_t *link) { (void)link; return false; }
bool annibale_usb_native_owned(void) { return false; }
void annibale_var_save_on_return(void) { }
void annibale_wifi_stop(void) { }
void annibale_cpufreq_init(void) { }
void annibale_net_init(void) { }
void annibale_ufs_init(void) { }
void annibale_bt_probe_init(void) { }
void annibale_virtio_input_init(void) { }
void loader_return_by_gesture(void) { printf("hackios-port: exit gesture ignored\n"); }

enum annibale_qtee_nfc_owner
annibale_qtee_nfc_secure_check(struct annibale_qtee_nfc_result *res_out)
{
	if (res_out != NULL) {
		memset(res_out, 0, sizeof(*res_out));
		res_out->owner = ANNIBALE_QTEE_NFC_UNKNOWN;
		res_out->transport_err = -1;
	}
	return ANNIBALE_QTEE_NFC_UNKNOWN;
}

void MiniAHSFirmwareReadyNotifierStart(void) { }


static struct annibale_qrtr_port *
qrtr_stub_open(annibale_qrtr_receive_t receive, annibale_qrtr_server_t server, void *context)
{
	(void)receive; (void)server; (void)context;
	return NULL;
}
static int
qrtr_stub_send(struct annibale_qrtr_port *port, uint32_t node, uint32_t to_port, const void *data, size_t length)
{
	(void)port; (void)node; (void)to_port; (void)data; (void)length;
	return ENXIO;
}
static int
qrtr_stub_lookup(struct annibale_qrtr_port *port, uint32_t service, uint32_t version, uint32_t instance)
{
	(void)port; (void)service; (void)version; (void)instance;
	return ENXIO;
}
static void
qrtr_stub_close(struct annibale_qrtr_port *port) { (void)port; }

const struct annibale_qrtr_ops annibale_qrtr = {
	.open = qrtr_stub_open,
	.send = qrtr_stub_send,
	.lookup = qrtr_stub_lookup,
	.close = qrtr_stub_close,
};
void annibale_qrtr_fresh(void) { }
void annibale_qrtr_attach(int (*send)(const void *data, uint32_t length)) { (void)send; }
void annibale_qrtr_input(const void *data, uint32_t length) { (void)data; (void)length; }
uint64_t annibale_qrtr_mpss_server_find(uint32_t service, uint32_t *node, uint32_t *port)
{
	(void)service;
	if (node != NULL) *node = 0;
	if (port != NULL) *port = 0;
	return 0;
}
void annibale_qrtr_counts(struct annibale_qrtr_counts *counts)
{
	if (counts != NULL) memset(counts, 0, sizeof(*counts));
}
void annibale_rest(uint32_t ms, uint32_t off_ms)
{
	(void)off_ms;
	delay_for_interval(ms, NSEC_PER_MSEC);
}
int annibale_cpufreq_thermal_snapshot(struct annibale_thermal_snapshot_v1 *out)
{
	if (out != NULL) {
		memset(out, 0, sizeof(*out));
	}
	return -1;
}
int annibale_spu_post_event(uint64_t registry_id, const void *data, uint32_t length)
{
	(void)registry_id; (void)data; (void)length;
	return -1;
}
int annibale_spu_set_virtual_id(uint64_t value)
{
	(void)value;
	return -1;
}
void loader_log_line_sync(const char *line)
{
	loader_log_line(line);
}
int ufshc_read_case_temp(int32_t *deci_c_out, uint64_t *captured_at_out,
    uint32_t *raw_out, uint32_t *flags_out)
{
	if (deci_c_out != NULL) *deci_c_out = 0;
	if (captured_at_out != NULL) *captured_at_out = 0;
	if (raw_out != NULL) *raw_out = 0;
	if (flags_out != NULL) *flags_out = 0;
	return -1;
}

/* Fingerprint / QTEE compatibility layer, ported with the qtee driver later. */
void annibale_cpufreq_fingerprint(bool active) { (void)active; }
bool MiniAppleKeyStoreArmBioUnlock(uint32_t ttl_sec) { (void)ttl_sec; return false; }
void MiniAppleKeyStoreDropBioUnlock(void) { }
bool MiniAppleCredentialManagerGrantBiometry(const uint8_t *ext_buf, size_t ext_len)
{
	(void)ext_buf; (void)ext_len; return false;
}
void MiniAppleCredentialManagerClearAllBiometry(void) { }
int annibale_qtee_compat_open_builtin(const char *app_name, struct annibale_qtee_compat_app *app_out)
{
	(void)app_name; if (app_out != NULL) memset(app_out, 0, sizeof(*app_out)); return -1;
}
void annibale_qtee_reserve_fp_firmware(void) { }
int annibale_qtee_compat_open_split_fw(const char *fw_base, const char *app_name,
    struct annibale_qtee_compat_app *app_out)
{
	(void)fw_base; (void)app_name; if (app_out != NULL) memset(app_out, 0, sizeof(*app_out)); return -1;
}
int annibale_qtee_compat_send(const struct annibale_qtee_compat_app *app,
    const void *req, size_t req_len, void *rsp, size_t rsp_len)
{
	(void)app; (void)req; (void)req_len; (void)rsp; (void)rsp_len; return -1;
}
void annibale_qtee_compat_close(struct annibale_qtee_compat_app *app) { (void)app; }
int annibale_qtee_vfs_load_apfs(void) { return -1; }
int annibale_qtee_vfs_flush_apfs(void) { return -1; }
bool annibale_qtee_vfs_has_bge_bins(void) { return false; }
