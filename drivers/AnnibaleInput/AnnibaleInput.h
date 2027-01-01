// SPDX-License-Identifier: BSD-2-Clause-Patent
#ifndef ANNIBALE_INPUT_H
#define ANNIBALE_INPUT_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ANNIBALE_INPUT_HID_TOUCH   (1u << 0)
#define ANNIBALE_INPUT_HID_BUTTONS (1u << 1)

bool annibale_input_hid_start(uint32_t flags);

#ifdef __cplusplus
}
#endif

#endif
