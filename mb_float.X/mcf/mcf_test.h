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
 * mcf_test.h -- floating-point port of the MCAF test harness
 *
 * Same structure and semantics as MCAF test_harness.h, but every injected or
 * overridden quantity is a float in SI units:
 *     currents [A], voltages [V], speeds [rad/s electrical], offsets [A or counts]
 *
 * ENABLE / GUARD
 *   All overrides, perturbations and non-NORMAL operating modes are ignored
 *   (and cleared) unless  mcf.systest.guard.key == MCF_TEST_GUARD_VALID.
 *
 * OPERATING MODE  (mcf.test.operatingMode)
 *   MCF_OM_QEI            6  test state machine, current loop on the angle of the quadrature encoder (mcf.qei)
 *   MCF_OM_HALL           5 test state machine, current loop on the angle of the three Hall sensors (mcf.hall)
 *   MCF_OM_HFI            4 test state machine, current loop on the angle of the high-frequency-injection observer
 *                            (mcf.hfi in mcf.h): initial position pulses, then HF voltage in the estimated d axis
 *                            (square wave at half the PWM frequency, or sine) -> rotor angle from the q-axis HF current
 *   MCF_OM_NORMAL         3  normal state machine, velocity + current loop
 *   MCF_OM_FORCE_CURRENT  2  test state machine, current loop only (velocity loop off)
 *   MCF_OM_FORCE_VOLTAGE_DQ 1 test state machine, vdq = vdqCmd + perturbation (no loops)
 *   MCF_OM_DISABLED       0  test state machine, PWM in minimal-impact (outputs idle)
 *
 * PERTURBATION  (square wave, symmetric)
 *   sqwave.value = +1 / -1 starts it (0 = off); sqwave.halfperiod in ISR cycles
 *   (50 us each).  Amplitudes: sqwave.velocity [rad/s el], sqwave.idq [A], sqwave.vdq [V].
 *   A very large halfperiod gives a DC step.
 */
#ifndef MCF_TEST_H
#define MCF_TEST_H

#include <stdint.h>
#include <stdbool.h>

#define MCF_TEST_HARNESS                    1
#define MCF_TEST_PROFILING                  1   /* ISR timestamps with the SCCP1 profiling timer */
#define MCF_TEST_ADC_OFFSET_COMPENSATION    1   /* current offset injection [A]                  */
#define MCF_TEST_ADC_GAIN_COMPENSATION      1   /* ADC reference-reading offset injection        */

typedef struct { float d; float q; } MCF_TEST_DQ;

enum
{
    MCF_OM_DISABLED         = 0,
    MCF_OM_FORCE_VOLTAGE_DQ = 1,
    MCF_OM_FORCE_CURRENT    = 2,
    MCF_OM_NORMAL           = 3,
    MCF_OM_HFI              = 4,  /* current loop on the angle of the HF-injection observer (mcf.hfi) */
    MCF_OM_HALL             = 5,  /* current loop on the angle of the Hall sensors (mcf.hall) */
    MCF_OM_QEI              = 6   /* current loop on the angle of the quadrature encoder (mcf.qei) */
};    /* MCF_OPERATING_MODE */

enum    /* MCF_TEST_CONSTANTS */
{
    MCF_TEST_OVERRIDE_VELOCITY_COMMAND     = 1,   /* speedCmdRpm is not written by the 1 ms tick     */
    MCF_TEST_OVERRIDE_COMMUTATION          = 2,   /* angle advances by overrideOmega, no estimator   */
    MCF_TEST_OVERRIDE_DC_LINK_COMPENSATION = 4,   /* duty uses overrideVdc instead of measured Vdc   */
    MCF_TEST_OVERRIDE_STALL_DETECTION      = 8,   /* stall fault disabled                            */
    MCF_TEST_OVERRIDE_D_AXIS_PRIORITY      = 16,  /* (float port: d-axis priority is always on)      */
    MCF_TEST_OVERRIDE_STARTUP_PAUSE        = 32,  /* hold startup in HOLD state                      */
    MCF_TEST_OVERRIDE_FLUX_CONTROL         = 64,  /* (no flux control in float port)                 */
    MCF_TEST_OVERRIDE_ZERO_SEQUENCE_MOD    = 128, /* duty = 0.5 + v/Vdc + overrideZeroSequenceOffset */

    MCF_TEST_GUARD_VALID = 0xD1A6,
    MCF_TEST_GUARD_RESET = 0x0000,

    MCF_TEST_FLAGS_SEIZURE_MAINLOOP = 0x0001,
    MCF_TEST_FLAGS_SEIZURE_ISR      = 0x0002,
    MCF_TEST_FLAGS_STACK_OVERFLOW   = 0x0004,

    MCF_TEST_FORCE_STATE_INACTIVE = 0,
    MCF_TEST_FORCE_STATE_RUN      = 1,
    MCF_TEST_FORCE_STATE_STOP     = 2,
    MCF_TEST_FORCE_STATE_STOP_NOW = 3
};

#define MCF_TEST_TIMESTAMP_CAPACITY 8
enum    /* MCF_TIMESTAMP_NAMES */
{
    MCF_TS_ISR_START = 0,   /* reference */
    MCF_TS_MEASURE_DONE,
    MCF_TS_STATE_MACHINE_DONE,
    MCF_TS_ESTIMATOR_DONE,
    MCF_TS_CONTROL_DONE,
    MCF_TS_OUTPUT_DONE,
    MCF_TS_DIAGNOSTICS,
    MCF_TS_END_OF_ISR
};

typedef struct
{
    uint16_t maxCount;      /* (period - 1) in ISR counts                      */
    uint16_t counter;
    uint16_t threshold;     /* below this counter value overrideOmega is applied */
} MCF_TEST_ONOFF;

typedef struct
{
    bool     triggerActive; /* set to 1 to start one averaging run             */
    uint16_t sampleCount;   /* number of samples per run                       */
    uint16_t count;         /* samples remaining                               */
    float    sum;
    float    average;       /* result: average of idq.q over the run [A]       */
} MCF_TRIGGERED_AVERAGE;

typedef struct
{
    struct
    {
        uint32_t    halfperiod;  /* half-period in ISR cycles                  */
        float       velocity;    /* velocity-command perturbation [rad/s el]   */
        MCF_TEST_DQ idq;         /* current perturbation [A]                   */
        MCF_TEST_DQ vdq;         /* voltage perturbation [V]                   */
        int16_t     value;       /* +1 / -1 running, 0 off                     */
        uint32_t    count;
    } sqwave;

    uint16_t        overrides;               /* MCF_TEST_OVERRIDE_* bits       */
    float           overrideOmega;           /* commutation speed [rad/s el]   */
    MCF_TEST_ONOFF  overrideCommutationOnOff;
    float           overrideZeroSequenceOffset; /* duty offset (per unit)      */
    float           overrideVdc;             /* [V] for DC link override       */

    uint16_t        operatingMode;           /* MCF_OPERATING_MODE             */
    uint16_t        forceStateChange;        /* MCF_TEST_FORCE_STATE_*         */
    bool            stopNow;
    bool            testRestartRequired;

    float           currentOffset[3];        /* [A] added to the phase currents */
    float           adcGainOffset[2];        /* [counts] added to ADC1/ADC2 reference readings */

    MCF_TRIGGERED_AVERAGE avg;

    uint16_t        timestampReference;
    uint16_t        timestamps[MCF_TEST_TIMESTAMP_CAPACITY];   /* profiling counter ticks */

    /* commutation override slew: overrideOmegaNow follows overrideOmega at overrideOmegaRate
     * [rad/s^2 el]; rate 0 = immediate (I-f drag tests of the motor identification)   */
    float           overrideOmegaRate;
    float           overrideOmegaNow;        /* commutation speed applied now [rad/s el] */
} MCF_TEST;

typedef struct
{
    uint16_t flags;           /* MCF_TEST_FLAGS_*                          */
    struct
    {
        uint16_t key;         /* must be MCF_TEST_GUARD_VALID              */
        uint16_t timeout;
    } guard;
} MCF_SYSTEST;

/* ------------------------------------------------------------------ */
/* accessors (all return the neutral value when the guard is not valid) */
/* ------------------------------------------------------------------ */
static inline bool MCF_TestOverride(const volatile MCF_TEST *t, uint16_t bit)
{
    return (t->overrides & bit) != 0u;
}

static inline bool MCF_TestOperatingModeHfi(const volatile MCF_TEST *t)
{
    return t->operatingMode == (uint16_t)MCF_OM_HFI;
}

static inline bool MCF_TestOperatingModeQei(const volatile MCF_TEST *t)
{
    return t->operatingMode == (uint16_t)MCF_OM_QEI;
}

static inline bool MCF_TestOperatingModeHall(const volatile MCF_TEST *t)
{
    return t->operatingMode == (uint16_t)MCF_OM_HALL;
}

static inline bool MCF_TestOperatingModeNormal(const volatile MCF_TEST *t)
{
    return t->operatingMode == (uint16_t)MCF_OM_NORMAL;
}

static inline bool MCF_TestCurrentLoopActive(const volatile MCF_TEST *t)
{
    return t->operatingMode >= (uint16_t)MCF_OM_FORCE_CURRENT;
}

static inline float MCF_TestPerturbVelocity(const volatile MCF_TEST *t) { return (float)t->sqwave.value * t->sqwave.velocity; }
static inline float MCF_TestPerturbIq(const volatile MCF_TEST *t)       { return (float)t->sqwave.value * t->sqwave.idq.q; }
static inline float MCF_TestPerturbId(const volatile MCF_TEST *t)       { return (float)t->sqwave.value * t->sqwave.idq.d; }
static inline float MCF_TestPerturbVq(const volatile MCF_TEST *t)       { return (float)t->sqwave.value * t->sqwave.vdq.q; }
static inline float MCF_TestPerturbVd(const volatile MCF_TEST *t)       { return (float)t->sqwave.value * t->sqwave.vdq.d; }

/* advance the square wave by one control cycle */
static inline void MCF_TestPerturbationUpdate(volatile MCF_TEST *t)
{
    const int16_t value = t->sqwave.value;
    if (value != 0)
    {
        const int16_t sign = (value < 0) ? -1 : 1;
        if (++t->sqwave.count >= t->sqwave.halfperiod)
        {
            t->sqwave.value = (int16_t)(-sign);
            t->sqwave.count = 0u;
        }
        else
        {
            t->sqwave.value = sign;
        }
    }
}

/* angular step per control cycle with optional on/off gating and slew; returns rad/s el */
static inline float MCF_TestOverrideOmega(volatile MCF_TEST *t, float ts)
{
    volatile MCF_TEST_ONOFF *o = &t->overrideCommutationOnOff;
    if (o->counter == 0u) { o->counter = o->maxCount; }
    else                  { --o->counter; }
    const float target = t->overrideOmega;
    const float rate   = t->overrideOmegaRate;
    float now = t->overrideOmegaNow;
    if (rate > 0.0f)
    {
        const float step = rate * ts;
        const float d = target - now;
        now += (d > step) ? step : ((d < -step) ? -step : d);
    }
    else
    {
        now = target;
    }
    t->overrideOmegaNow = now;
    return (o->counter < o->threshold) ? now : 0.0f;
}

static inline bool MCF_TestCheckStopNowAndReset(volatile MCF_TEST *t)
{
    const bool r = t->stopNow;
    t->stopNow = false;
    return r;
}

static inline void MCF_TriggeredAverageStep(volatile MCF_TRIGGERED_AVERAGE *a, float input)
{
    if (a->triggerActive)
    {
        a->sum += input;
        if (--a->count == 0u)
        {
            a->average       = a->sum / (float)a->sampleCount;
            a->count         = a->sampleCount;
            a->sum           = 0.0f;
            a->triggerActive = false;
        }
    }
}

/* ------------------------------------------------------------------ */
void MCF_TestInit(volatile MCF_TEST *t, volatile MCF_SYSTEST *s);
void MCF_TestRestart(volatile MCF_TEST *t);
void MCF_TestGuard(volatile MCF_TEST *t, const volatile MCF_SYSTEST *s);
void MCF_TestStepIsr(const volatile MCF_SYSTEST *s);    /* ISR seizure test      */
void MCF_TestStepMain(const volatile MCF_SYSTEST *s);   /* main-loop seizure / stack overflow */
void MCF_TestProfilingStart(void);
uint16_t MCF_TestProfilingCounter(void);

#if MCF_TEST_PROFILING
static inline void MCF_CaptureTimestamp(volatile MCF_TEST *t, int k)
{
    if ((k >= 0) && (k < MCF_TEST_TIMESTAMP_CAPACITY))
    {
        t->timestamps[k] = (uint16_t)(MCF_TestProfilingCounter() - t->timestampReference);
    }
}
#else
static inline void MCF_CaptureTimestamp(volatile MCF_TEST *t, int k) { (void)t; (void)k; }
#endif

#endif /* MCF_TEST_H */
