#include <stdbool.h>
#include <stdint.h>

/* Weak providers for optional siblings that have not been componentized yet.
 * Strong implementations in AnnibaleSPU / the USB component override these. */
__attribute__((weak)) bool AnnibaleSPUStart(void) { return true; }

__attribute__((weak)) uint64_t annibale_soc_slept_ms(void) { return 0; }

__attribute__((weak)) bool annibale_usb_native_link_state(bool *attached_out, uint32_t *link_out)
{
	if (attached_out) { *attached_out = false; }
	if (link_out) { *link_out = 0; }
	return false;
}
