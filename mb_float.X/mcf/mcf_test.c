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
 * mcf_test.c -- floating-point port of the MCAF test harness (see mcf_test.h)
 */
#include <xc.h>
#include <string.h>
#include "mcf_test.h"
#include "hal.h"

void MCF_TestRestart(volatile MCF_TEST *t)
{
    t->sqwave.idq.d = 0.0f;
    t->sqwave.idq.q = 0.0f;
    t->sqwave.vdq.d = 0.0f;
    t->sqwave.vdq.q = 0.0f;
    t->sqwave.velocity = 0.0f;
    t->sqwave.value = 0;
    t->sqwave.count = 0u;

    t->overrides = 0u;
    t->overrideOmega = 0.0f;
    t->overrideOmegaRate = 0.0f;
    t->overrideOmegaNow = 0.0f;
    t->overrideCommutationOnOff.maxCount = 0u;
    t->overrideCommutationOnOff.counter = 0u;
    t->overrideCommutationOnOff.threshold = 1u;
    t->overrideZeroSequenceOffset = 0.0f;
    t->overrideVdc = 0.0f;
    t->testRestartRequired = false;
}

void MCF_TestInit(volatile MCF_TEST *t, volatile MCF_SYSTEST *s)
{
    (void)memset((void *)t, 0, sizeof(*t));
    MCF_TestRestart(t);
    t->operatingMode    = MCF_OM_NORMAL;
    t->forceStateChange = MCF_TEST_FORCE_STATE_INACTIVE;
    t->stopNow          = false;
    t->avg.sampleCount  = 256u;
    t->avg.count        = 256u;

    s->flags = 0u;
    s->guard.key = MCF_TEST_GUARD_RESET;
    s->guard.timeout = 0u;
}

/* without the guard key every test feature is switched off */
void MCF_TestGuard(volatile MCF_TEST *t, const volatile MCF_SYSTEST *s)
{
    if (s->guard.key != (uint16_t)MCF_TEST_GUARD_VALID)
    {
        t->overrides     = 0u;
        t->operatingMode = MCF_OM_NORMAL;
        t->sqwave.value  = 0;
    }
}

static inline bool CheckFlags(const volatile MCF_SYSTEST *s, uint16_t mask)
{
    return (s->guard.key == (uint16_t)MCF_TEST_GUARD_VALID) && ((s->flags & mask) != 0u);
}

static void TriggerSeizure(void)
{
    while (1) { __asm__ volatile ("nop"); }     /* watchdog must reset the chip */
}

static uint16_t stack_overflow_helper(void)
{
    volatile uint16_t wasted_space[8];
    wasted_space[0] = 0;
    return (uint16_t)(stack_overflow_helper() + wasted_space[0]);
}

void MCF_TestStepIsr(const volatile MCF_SYSTEST *s)
{
    if (CheckFlags(s, MCF_TEST_FLAGS_SEIZURE_ISR)) { TriggerSeizure(); }
}

void MCF_TestStepMain(const volatile MCF_SYSTEST *s)
{
    if (CheckFlags(s, MCF_TEST_FLAGS_SEIZURE_MAINLOOP)) { TriggerSeizure(); }
    if (CheckFlags(s, MCF_TEST_FLAGS_STACK_OVERFLOW))   { (void)stack_overflow_helper(); }
}

void MCF_TestProfilingStart(void)
{
    HAL_ProfilingCounter_Start();
}

uint16_t MCF_TestProfilingCounter(void)
{
    return HAL_ProfilingCounter_Get();
}
