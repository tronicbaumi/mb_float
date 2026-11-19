/**
 * mcf_traps.c -- trap / unexpected-interrupt handlers.
 * Switches all PWM outputs off and halts (watchdog reset follows).
 */
#include <xc.h>
#include <stdint.h>
#include "hal.h"
#include "system/traps.h"

static volatile uint16_t mcf_trapCode = 0xFFFFu;

void TRAPS_halt_on_error(uint16_t code)
{
    mcf_trapCode = code;
    HAL_PWM_Outputs_Disable();
    HAL_LedGp2_Activate();
#ifdef __DEBUG
    __builtin_software_breakpoint();
#endif
    while (1) { }
}

void __attribute__((interrupt, no_auto_psv, keep, section("error_handler"), noreturn)) _DefaultInterrupt(void)
{
    mcf_trapCode = (uint16_t)(0x100u + HAL_InterruptVector_Get());
    HAL_PWM_Outputs_Disable();
    HAL_LedGp2_Activate();
    while (1) { }
}
