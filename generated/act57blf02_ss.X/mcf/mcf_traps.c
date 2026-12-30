/*******************************************************************************
* SOFTWARE LICENSE AGREEMENT
*
* (c) [2026] Microchip Technology Inc. and its subsidiaries
*
* Subject to your compliance with these terms, you may use this Microchip
* software and any derivatives exclusively with Microchip products.
* You are responsible for complying with third party license terms applicable to
* your use of third party software (including open source software) that may
* accompany this Microchip software.
*
* Redistribution of this Microchip software in source or binary form is allowed
* and must include the above terms of use and the following disclaimer with the
* distribution and accompanying materials.
*
* SOFTWARE IS "AS IS." NO WARRANTIES, WHETHER EXPRESS, IMPLIED OR STATUTORY,
* APPLY TO THIS SOFTWARE, INCLUDING ANY IMPLIED WARRANTIES OF NON-INFRINGEMENT,
* MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE. IN NO EVENT WILL
* MICROCHIP BE LIABLE FOR ANY INDIRECT, SPECIAL, PUNITIVE, INCIDENTAL OR
* CONSEQUENTIAL LOSS, DAMAGE, COST OR EXPENSE OF ANY KIND WHATSOEVER RELATED TO
* THE SOFTWARE, HOWEVER CAUSED, EVEN IF MICROCHIP HAS BEEN ADVISED OF THE
* POSSIBILITY OR THE DAMAGES ARE FORESEEABLE. TO THE FULLEST EXTENT ALLOWED BY
* LAW, MICROCHIP'S TOTAL LIABILITY ON ALL CLAIMS RELATED TO THE SOFTWARE WILL
* NOT EXCEED AMOUNT OF FEES, IF ANY, YOU PAID DIRECTLY TO MICROCHIP FOR THIS
* SOFTWARE
*
* You agree that you are solely responsible for testing the code and
* determining its suitability.  Microchip has no obligation to modify, test,
* certify, or support the code.
*
*******************************************************************************/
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

void __attribute__((interrupt, no_auto_psv)) _DefaultInterrupt(void);
void __attribute__((interrupt, no_auto_psv, keep, section("error_handler"), noreturn)) _DefaultInterrupt(void)
{
    mcf_trapCode = (uint16_t)(0x100u + HAL_InterruptVector_Get());
    HAL_PWM_Outputs_Disable();
    HAL_LedGp2_Activate();
    while (1) { }
}
