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
 * mcf.c -- floating-point sensorless FOC for dsPIC33AK128MC106 / MCLV-48V-300W
 *
 * Port of the MCAF (motorBench R9) control chain to single precision floating
 * point.  Every physical value (current [A], voltage [V], speed [rad/s],
 * angle [rad], time [s], inductance [H], ...) is carried as a float in SI units.
 * No Q-format scaling remains anywhere in this module.
 *
 *  ADC ISR (20 kHz)
 *   |- read ADC, scale to A / V
 *   |- Clarke, Park (angle from previous cycle)
 *   |- PLL back-EMF estimator           (port of MCAF commutation/pll.c)
 *   |- I-f startup state machine        (port of MCAF startup.c)
 *   |- velocity PI (1 kHz) + dq current PI (20 kHz)
 *   |- inverse Park, SVM (min/max zero sequence injection), PWM duty
 *   `- supervision (faults, state machine)
 */
#include <xc.h>
#include <math.h>
#include <string.h>
#include "mcf.h"
#include "hal.h"
#include "timing.h"
#include "diagnostics.h"
#include "mcf_test.h"
#include "mdfu_boot_entry.h"
#if defined(MDFU_SECURE) && MDFU_SECURE
#include "secure_gate.h"
#endif

MCF_DATA mcf;

/* ------------------------------------------------------------------ */
/* small helpers                                                       */
/* ------------------------------------------------------------------ */
static inline float absf(float x) { return __builtin_fabsf(x); }

static inline float clampf(float x, float lo, float hi)
{
    return (x < lo) ? lo : ((x > hi) ? hi : x);
}

static inline float minf(float a, float b) { return (a < b) ? a : b; }

static inline float wrapPi(float angle)
{
    float x = angle;
    if (x > MCF_PI_VAL)       { x -= MCF_TWO_PI; }
    else if (x < -MCF_PI_VAL) { x += MCF_TWO_PI; }
    else
    {
        /* no action */
    }
    return x;
}

/* conversion factors from the run-time pole pairs (MotParUpdate) */
static float elPerRpm = MCF_RPM_TO_RADS * MCF_POLE_PAIRS;      /* rpm mech -> rad/s el */
static float rpmPerEl = 1.0f / (MCF_RPM_TO_RADS * MCF_POLE_PAIRS);

static void MotParUpdate(void)
{
    float pp = mcf.mot.polePairs;
    if (!(pp >= 1.0f)) { pp = 1.0f; }                  /* also catches NaN */
    if (pp > 100.0f)   { pp = 100.0f; }
    elPerRpm = MCF_RPM_TO_RADS * pp;
    rpmPerEl = 1.0f / elPerRpm;
}

static inline float sqrtPos(float x)
{
    return (x > 0.0f) ? __builtin_sqrtf(x) : 0.0f;
}

static inline void sincosOf(float theta, MCF_SINCOS *sc)
{
    sc->sin = sinf(theta);
    sc->cos = cosf(theta);
}

static float PiStep(MCF_PI *p, float ref, float meas, float ts)
{
    const float e   = ref - meas;
    const float i   = p->integ + (p->ki * ts * e);
    float out       = (p->kp * e) + i;

    /* conditional integration (anti-windup) */
    if (out > p->outMax)
    {
        out = p->outMax;
        if (e < 0.0f) { p->integ = i; }
    }
    else if (out < p->outMin)
    {
        out = p->outMin;
        if (e > 0.0f) { p->integ = i; }
    }
    else
    {
        p->integ = i;
    }
    p->integ = clampf(p->integ, p->outMin, p->outMax);
    p->out = out;
    return out;
}

/* ------------------------------------------------------------------ */
/* PWM state helpers                                                   */
/* ------------------------------------------------------------------ */
static void PwmMinimalImpact(void)
{
    /* upper FETs off, lower FETs on for the shortest permitted time: keeps the
     * bootstrap capacitors charged without driving the motor              */
    HAL_PWM_LowerTransistorsOverride_Disable();
    HAL_PWM_LowerTransistorsDutyCycle_Set(HAL_PARAM_PWM_PERIOD_COUNTS,
                                          HAL_PARAM_MIN_LOWER_DUTY_COUNTS);
}

static void PwmEnableMinDuty(void)
{
    HAL_PWM_LowerTransistorsOverride_Disable();
    HAL_PWM_DutyCycle_SetIdentical(HAL_PARAM_MIN_DUTY_COUNTS);
    HAL_PWM_UpperTransistorsOverride_Disable();
}

static void PwmAllOff(void)
{
    HAL_PWM_Outputs_Disable();
}

/* ------------------------------------------------------------------ */
/* Measurement: ADC counts -> A, V                                     */
/* ------------------------------------------------------------------ */
/* Supply voltage estimate for the regen limit. Frozen while the q current brakes, so
 * regenerated energy cannot raise its own limit. */
static void SupplyTrack(void)
{
    const MCF_STATE s = mcf.sys.state;
    const bool driving = (s == MCF_ST_STARTING) || (s == MCF_ST_RUNNING) || (s == MCF_ST_TEST_ENABLE);
    const bool braking = driving && ((mcf.ctl.direction > 0) ? (mcf.meas.idq.q < 0.0f) : (mcf.meas.idq.q > 0.0f));

    if (mcf.sys.vdcSupply <= 0.0f)
    {
        mcf.sys.vdcSupply = mcf.meas.vdc;
    }
    else if (!braking)
    {
        mcf.sys.vdcSupply += (mcf.meas.vdc - mcf.sys.vdcSupply) * (MCF_TS / MCF_VDC_SUPPLY_TAU);
    }
    else
    {
        /* no action */
    }

    const float limit = minf(mcf.sys.vdcSupply + MCF_VDC_REGEN_MARGIN, MCF_VDC_REGEN_MAX);
    mcf.sys.vdcRegenLimit = limit;
    if (mcf.meas.vdc > limit)
    {
        mcf.sys.regenBlock = true;
    }
    else if (mcf.meas.vdc < (limit - MCF_VDC_REGEN_HYST))
    {
        mcf.sys.regenBlock = false;
    }
    else
    {
        /* no action */
    }
}

static void MeasureStep(void)
{
    const uint16_t rawA   = HAL_ADC_ValuePhaseACurrent();
    const uint16_t rawB   = HAL_ADC_ValuePhaseBCurrent();
    const uint16_t rawVdc = HAL_ADC_ValueDCLinkVoltage();

    mcf.meas.rawIa  = rawA;
    mcf.meas.rawIb  = rawB;
    mcf.meas.rawVdc = rawVdc;

    mcf.meas.vdc = (float)rawVdc * MCF_V_PER_COUNT;
    SupplyTrack();

    if (mcf.sys.state == MCF_ST_INIT)
    {
        /* accumulate zero-current offsets and per-core reference readings */
        if ((mcf.cal.count < MCF_OFFSET_CAL_SAMPLES) && (mcf.sys.timer >= 302u))
        {
            mcf.cal.sumA  += (float)rawA;
            mcf.cal.sumB  += (float)rawB;
            mcf.cal.sumGA += (float)HAL_ADC_ValueUpperVoltageDivider(1) + mcf.test.adcGainOffset[0];
            mcf.cal.sumGB += (float)HAL_ADC_ValueUpperVoltageDivider(2) + mcf.test.adcGainOffset[1];
            mcf.cal.count++;
        }
        mcf.meas.ic = 0.0f; mcf.meas.ib = 0.0f; mcf.meas.ia = 0.0f;
    }
    else
    {
        /* all three current channels are inverted on this board */
        mcf.meas.ia = (MCF_I_SIGN * ((float)rawA - mcf.cal.offsetA) * (MCF_I_PER_COUNT * mcf.cal.gainA)) + mcf.test.currentOffset[0];
        mcf.meas.ib = (MCF_I_SIGN * ((float)rawB - mcf.cal.offsetB) * (MCF_I_PER_COUNT * mcf.cal.gainB)) + mcf.test.currentOffset[1];
        mcf.meas.ic = -(mcf.meas.ia + mcf.meas.ib) + mcf.test.currentOffset[2];
    }
}

static void CalibrationFinish(void)
{
    const float n = (float)MCF_OFFSET_CAL_SAMPLES;
    mcf.cal.offsetA = mcf.cal.sumA / n;
    mcf.cal.offsetB = mcf.cal.sumB / n;

    float ga = (MCF_ADC_REF_NOMINAL * MCF_ADC_COUNTS) / (mcf.cal.sumGA / n);
    float gb = (MCF_ADC_REF_NOMINAL * MCF_ADC_COUNTS) / (mcf.cal.sumGB / n);
    if ((ga < 0.9f) || (ga > 1.1f)) { ga = 1.0f; }
    if ((gb < 0.9f) || (gb > 1.1f)) { gb = 1.0f; }
    mcf.cal.gainA = ga;
    mcf.cal.gainB = gb;

    const float mid = 32768.0f;
    if ((absf(mcf.cal.offsetA - mid) > MCF_OFFSET_CAL_RANGE) ||
        (absf(mcf.cal.offsetB - mid) > MCF_OFFSET_CAL_RANGE))
    {
        mcf.sys.faults |= MCF_FLT_CAL;
    }
    mcf.cal.done = true;
}

/* ------------------------------------------------------------------ */
/* Transforms                                                          */
/* ------------------------------------------------------------------ */
static inline void ClarkeAB(float a, float b, MCF_AB *o)
{
    o->alpha = a;
    o->beta  = (a + (2.0f * b)) * MCF_INV_SQRT3;
}

static inline void Park(const MCF_AB *i, const MCF_SINCOS *sc, MCF_DQ *o)
{
    o->d =  (i->alpha * sc->cos) + (i->beta * sc->sin);
    o->q = (-i->alpha * sc->sin) + (i->beta * sc->cos);
}

static inline void ParkInv(const MCF_DQ *v, const MCF_SINCOS *sc, MCF_AB *o)
{
    o->alpha = (v->d * sc->cos) - (v->q * sc->sin);
    o->beta  = (v->d * sc->sin) + (v->q * sc->cos);
}

/* ------------------------------------------------------------------ */
/* Sensorless PLL estimator  (MCAF commutation/pll.c, in SI units)     */
/* ------------------------------------------------------------------ */
static MCF_AB estVPrev;   /* voltage applied one cycle earlier (delay match) */

static void EstimatorReset(void)
{
    (void)memset(&mcf.est, 0, sizeof(mcf.est));
    estVPrev.beta = 0.0f; estVPrev.alpha = 0.0f;
}

static void EstimatorStep(void)
{
    const MCF_AB *ia = &mcf.meas.iab;
    const bool lowSpeed = absf(mcf.est.omega) < mcf.mot.lsThreshold;
    const float n  = lowSpeed ? (float)MCF_PLL_LS_DECIM : 1.0f;
    const uint16_t oldIdx = lowSpeed ? ((mcf.est.histIdx + 1u) & (MCF_PLL_LS_DECIM - 1u))
                                     : mcf.est.histIdx;
    const MCF_AB *old = &mcf.est.iabHist[oldIdx];

    const float dtN   = n * MCF_TS;
    const float dLim  = mcf.mot.diLimit * dtN;
    const float dIa   = clampf(ia->alpha - old->alpha, -dLim, dLim);
    const float dIb   = clampf(ia->beta  - old->beta,  -dLim, dLim);

    /* inductive voltage drop  L * di/dt  */
    const float rs   = mcf.estPar.rs;
    const float l0   = mcf.estPar.l0;
    const float vLa = l0 * dIa / dtN;
    const float vLb = l0 * dIb / dtN;

    mcf.est.histIdx = (mcf.est.histIdx + 1u) & (MCF_PLL_LS_DECIM - 1u);
    mcf.est.iabHist[mcf.est.histIdx] = *ia;

    /* back-EMF in alpha/beta:  e = v - R*i - L*di/dt  (voltage delayed to match current) */
    mcf.est.es.alpha = estVPrev.alpha - (rs * ia->alpha) - vLa;
    mcf.est.es.beta  = estVPrev.beta  - (rs * ia->beta)  - vLb;
    estVPrev = mcf.ctl.vabApplied;

    MCF_SINCOS sc;
    sincosOf(mcf.est.theta, &sc);
    mcf.est.esdq.d =  (mcf.est.es.alpha * sc.cos) + (mcf.est.es.beta * sc.sin);
    mcf.est.esdq.q =  (mcf.est.es.beta  * sc.cos) - (mcf.est.es.alpha * sc.sin);

    float kE = mcf.estPar.kEsdq * MCF_TS;
    if (kE > 0.5f) { kE = 0.5f; }
    mcf.est.esdqF.d += kE * (mcf.est.esdq.d - mcf.est.esdqF.d);
    mcf.est.esdqF.q += kE * (mcf.est.esdq.q - mcf.est.esdqF.q);

    /* sign selection: above base speed use the sign of e_q, below use the sign of speed */
    const bool negateEsd = (absf(mcf.est.omega) > mcf.mot.baseSpeed)
                         ? (mcf.est.esdqF.q > 0.0f)
                         : (mcf.est.omega   > 0.0f);
    const float deltaEs = negateEsd ? (mcf.est.esdqF.q - mcf.est.esdqF.d)
                                    : (mcf.est.esdqF.q + mcf.est.esdqF.d);

    const float flux = (mcf.estPar.flux > 1.0e-6f) ? mcf.estPar.flux : MCF_FLUX_E;   /* guards against 0 / garbage only */
    mcf.est.omegaMr = deltaEs / flux;                       /* rad/s electrical */
    mcf.est.rho     = wrapPi(mcf.est.rho + (mcf.est.omegaMr * MCF_TS));
    mcf.est.theta   = mcf.est.rho;
    float kV = mcf.estPar.kVel * MCF_TS;
    if (kV > 0.5f) { kV = 0.5f; }
    mcf.est.omega  += kV * (mcf.est.omegaMr - mcf.est.omega);
}

/* ------------------------------------------------------------------ */
/* Open-loop (I-f) startup  (MCAF startup.c, in SI units)              */
/* ------------------------------------------------------------------ */
static void StartupReset(int8_t direction)
{
    (void)memset(&mcf.start, 0, sizeof(mcf.start));
    mcf.start.state    = MCF_SU_BOOTSTRAP;
    mcf.start.theta    = MCF_ST_RAMPUP_ANGLE;
    mcf.start.iNominal = mcf.mot.stCurrent * (float)direction;
}

static float StartupDamping(float nominal, bool force)
{
    float result;

    if (force || (absf(mcf.start.omega) > mcf.mot.stDampThresh))
    {
        const float lim = mcf.mot.stDampIqMax;
        const float d = clampf((mcf.start.omega - mcf.est.omega) * mcf.mot.stDampGain, -lim, lim);
        result = nominal + d;
    }
    else
    {
        result = nominal;
    }

    return result;
}

/* returns true while angle is generated by the open-loop generator */
static bool StartupStep(float *iqCmd, int8_t direction)
{
    float iqNext = *iqCmd;
    const float dir = (float)direction;

    switch (mcf.start.state)
    {
    case MCF_SU_BOOTSTRAP:
        if (!mcf.start.enable)       { break; }          /* test mode: startup stays idle */
        if (mcf.start.counter < 1u) { mcf.start.counter++; }
        else                         { mcf.start.state = MCF_SU_RAMPUP; }
        break;

    case MCF_SU_RAMPUP:
    {
        const float d = mcf.start.iNominal - *iqCmd;
        const float rampStep = mcf.mot.stRamp * MCF_TS;
        if (absf(d) <= rampStep)
        {
            iqNext = mcf.start.iNominal;
            mcf.start.state = MCF_SU_ALIGN;
            mcf.start.theta += MCF_ST_ALIGN_DELTA;
        }
        else
        {
            iqNext = *iqCmd + ((d > 0.0f) ? rampStep : -rampStep);
        }
        break;
    }

    case MCF_SU_ALIGN:
        mcf.start.state = MCF_SU_ACCEL0;       /* STARTUP_ALIGN_TIME = 0 */
        break;

    case MCF_SU_ACCEL0:
        if (absf(mcf.start.omega) >= mcf.mot.stOmega0) { mcf.start.state = MCF_SU_ACCEL1; }
        else { mcf.start.omega += mcf.mot.stAccel0 * dir * MCF_TS; }
        iqNext = StartupDamping(mcf.start.iNominal, false);
        break;

    case MCF_SU_ACCEL1:
        if (absf(mcf.start.omega) >= mcf.mot.stOmega1)
        {
            mcf.start.counter = 0;
            mcf.start.state = MCF_SU_HOLD;
        }
        else { mcf.start.omega += mcf.mot.stAccel1 * dir * MCF_TS; }
        iqNext = StartupDamping(mcf.start.iNominal, false);
        break;

    case MCF_SU_HOLD:                           /* STARTUP_HOLD_TIME = 0 */
        iqNext = StartupDamping(mcf.start.iNominal, true);
        if (MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_STARTUP_PAUSE)) { break; }   /* held by test harness */
        mcf.start.torqueCmd = iqNext;
        mcf.start.state = MCF_SU_RAMPDOWN;
        break;

    case MCF_SU_RAMPDOWN:
        mcf.start.torqueCmd -= mcf.start.torqueCmd * (MCF_ST_RAMPDOWN_RATE * MCF_TS);
        iqNext = StartupDamping(mcf.start.torqueCmd, true);
        if ((absf(mcf.start.torqueCmd) <= mcf.mot.stRampdownEndI) ||
            (absf(mcf.start.thetaError) < MCF_ST_THETA_DELTA))
        {
            mcf.start.complete = true;
            mcf.start.state    = MCF_SU_TRANSITION;
        }
        break;

    case MCF_SU_TRANSITION:
    {
        const float step = MCF_ST_THETA_CONVERGE * MCF_TS;
        if (absf(mcf.start.thetaError) > step)
        {
            mcf.start.thetaError += (mcf.start.thetaError < 0.0f) ? step : -step;
        }
        else
        {
            mcf.start.thetaError = 0.0f;
            mcf.start.state = MCF_SU_COMPLETE;
        }
        break;
    }

    default:
        break;
    }

    *iqCmd = iqNext;
    return mcf.start.state < MCF_SU_TRANSITION;
}

/* ------------------------------------------------------------------ */
/* Cogging / periodic torque ripple: harmonic feedforward + demodulation */
/* ------------------------------------------------------------------ */
/* The table holds torque-domain current coefficients; the command is the table seen through the inverse of the
 * current loop (first order, bandwidth Kp/L, plus the 1.5 sample voltage delay), evaluated at the present speed:
 * gain sqrt(1+(w/wbw)^2) and phase lead atan(w/wbw) + 1.5*Ts*w for every harmonic. */
#define MCF_COG_NH_F    ((float)MCF_COG_NH)
static float cogGc[MCF_COG_NH]; static float cogGs[MCF_COG_NH];     /* g*cos(lead), g*sin(lead) per harmonic */
static float cogFade;

static void CogInit(void)
{
    static const float tab[2 * MCF_COG_NH] = MCF_COG_TABLE;
    mcf.cog.magic  = MCF_COG_MAGIC;
    mcf.cog.gain   = MCF_COG_GAIN;
    mcf.cog.minRpm = MCF_COG_RPM_MIN;
    volatile float *p = &mcf.cog.a1;
    for (uint16_t i = 0u; i < (2u * (uint16_t)MCF_COG_NH); i++) { p[i] = tab[i]; }
    for (uint16_t h = 0u; h < (uint16_t)MCF_COG_NH; h++) { cogGc[h] = 1.0f; cogGs[h] = 0.0f; }
}

/* 1 kHz: speed dependent gain / lead of the harmonics and the speed fade */
static void CogSlowUpdate(void)
{
    const float w   = absf(mcf.est.omega);
    const float rpm = w * rpmPerEl;
    const float full = mcf.mot.cogRpmFull; const float zero = mcf.mot.cogRpmZero;
    cogFade = (zero > full) ? (1.0f - clampf((rpm - full) / (zero - full), 0.0f, 1.0f)) : ((rpm <= full) ? 1.0f : 0.0f);
    /* current-loop bandwidth Kp/L of the q axis (run-time gain and estimator model) */
    const float l0 = mcf.estPar.l0;
    const float bw = (l0 > 1.0e-7f) ? (mcf.ctl.piQ.kp / l0) : (MCF_KP_IQ / MCF_LQ);
    const float invBw = (bw > 1.0f) ? (1.0f / bw) : 1.0f;
    for (uint16_t i = 0u; i < (uint16_t)MCF_COG_NH; i++)
    {
        const uint32_t harmonic = (uint32_t)i + 1u;
        const float om = (float)harmonic * w;
        const float x  = om * invBw;
        MCF_SINCOS d;
        sincosOf(om * (1.5f * MCF_TS), &d);                        /* voltage delay */
        cogGc[i] = d.cos - (x * d.sin);                              /* (1 + j x) * e^{j d} = sqrt(1+x^2) e^{j (atan x + d)} */
        cogGs[i] = d.sin + (x * d.cos);
    }
}

/* 20 kHz: feedforward torque current; also accumulates the demodulated speed ripple while mcf.cog.acc = 1 */
static float CogStep(void)
{
    float result;

    static float cogWslow;
    const float omega = mcf.est.omega;
    const float rd    = omega - cogWslow;
    cogWslow += (MCF_TS * 5.0f) * rd;                              /* 0.2 s time constant: removes the mean speed */

    const bool use = ((absf(omega) * rpmPerEl) >= mcf.cog.minRpm);
    const bool acc = use && (mcf.cog.acc != 0u);
    const float gain = mcf.cog.gain * cogFade;
    if (!use || (!acc && (gain == 0.0f)))
    {
        result = 0.0f;
    }
    else
    {
        const float c1 = mcf.ctl.sc.cos; const float s1 = mcf.ctl.sc.sin;
        volatile float *tab = &mcf.cog.a1;
        volatile float *rc  = &mcf.cog.rc1;
        float Cm = 1.0f; float Sm = 0.0f; float Ch = c1; float Sh = s1;
        float ff = 0.0f;
        for (uint16_t i = 0u; i < (uint16_t)MCF_COG_NH; i++)
        {
            if (acc)
            {
                rc[2u * i]      += rd * Ch;
                rc[(2u * i) + 1u] += rd * Sh;
            }
            ff += (tab[2u * i] * ((Ch * cogGc[i]) - (Sh * cogGs[i]))) + (tab[(2u * i) + 1u] * ((Sh * cogGc[i]) + (Ch * cogGs[i])));
            const float Cn = (2.0f * c1 * Ch) - Cm;                      /* cos((h+1)x) = 2 cos x cos(hx) - cos((h-1)x) */
            const float Sn = (2.0f * c1 * Sh) - Sm;
            Cm = Ch;  Sm = Sh;  Ch = Cn;  Sh = Sn;
        }
        if (acc) { mcf.cog.accN += 1.0f; }
        result = ff * gain;
    }

    return result;
}

/* ------------------------------------------------------------------ */
/* High-frequency injection (HFI): initial position pulses + observer  */
/* (mcf.test.operatingMode = MCF_OM_HFI, parameters and monitor: mcf.hfi) */
/* ------------------------------------------------------------------ */
/* Timing of the current measurement: the current sampled in control cycle k contains the voltage commanded in cycle
 * k-2 (the same 1.5 sample delay the back-EMF estimator compensates), i.e.  i[k] - i[k-1] = Ts * L^-1 * v[k-2].      */
#define MCF_HFI_POL_REPEAT  8u       /* polarity: number of (+d, -d) pulse pairs that are summed                    */
#define MCF_HFI_SQ_K_LP     0.08f    /* square wave: demodulation low-pass per control cycle (corner 1.6 krad/s)  */
#define MCF_HFI_SQ_K_DEN    0.01f    /* square wave: low-pass of the d-axis amplitude (it only normalises)         */
#define MCF_HFI_SQ_DEN_MIN  0.003f   /* [A] smallest usable d-axis HF current                                       */
static float hfiDelta;                  /* (1/Ld - 1/Lq)/2 [1/H]                                                  */
static float hfiWh;                     /* sine carrier [rad/s]                                                   */
static float hfiKHp; static float hfiKLp;            /* high-pass / demodulation low-pass coefficients per cycle (sine)       */
static float hfiKInv;                   /* Lq / (Lq - Ld): current ratio -> angle (small signal)                 */
static float hfiKp; static float hfiKi;              /* PLL                                                                   */
static float hfiAccelMech;              /* acceleration the PLL can follow [rad/s^2 mech]: 0.15 wn^2 / pole pairs */

static uint16_t hfiK; static uint16_t hfiC;             /* pulse index, cycle within the pulse                                   */
static float    hfiPeak;                /* largest current rise along the pulse so far                           */
static float    hfiZr; static float hfiZi; static float hfiSumA;  /* sums for the 2nd harmonic of the scan                                 */
static MCF_AB   hfiI1; static MCF_AB hfiI2;           /* i[k-1], i[k-2]                                                        */
static MCF_SINCOS hfiScOld;             /* sin / cos of the injection angle two cycles ago                       */
static float    hfiPh; static float hfiIqLp; static float hfiIqLp2; static float hfiIdLp; static float hfiIdLp2; static float hfiNum; static float hfiDen;
static int16_t  hfiSq;
static float    hfiIqRamp; static float hfiIdRamp;

static void HfiInit(void)
{
    volatile MCF_HFI *h = &mcf.hfi;
    h->magic       = MCF_HFI_MAGIC;
    h->initDetect  = 1u;
    h->vh          = 2.0f;
    h->fh          = 3000.0f;
    h->ld          = MCF_LD;
    h->lq          = MCF_LQ;
    h->pllBw       = 125.0f;
    h->pllZeta     = 1.0f;
    h->iSlew       = 2000.0f;
    h->maxRpm      = 1000.0f;
    h->pulseCycles = 2u;
    h->polCycles   = 3u;
    h->settleCycles= 40u;
    h->pulseV      = 3.0f;
    h->polV        = 4.0f;
    h->pulseIMax   = 8.0f;
    h->polMin      = 0.006f;
}

/* 1 kHz: everything that needs divisions or trigonometry and only depends on the parameters */
static void HfiParUpdate(void)
{
    volatile MCF_HFI *h = &mcf.hfi;
    const float ld = h->ld; const float lq = h->lq;
    hfiDelta = ((ld > 1.0e-7f) && (lq > 1.0e-7f)) ? (0.5f * ((1.0f / ld) - (1.0f / lq))) : 0.0f;
    h->anisoExp = ((ld > 1.0e-7f) && (lq > 1.0e-7f)) ? (absf(lq - ld) / (lq + ld)) : 0.0f;

    const float fs = 1.0f / MCF_TS;
    const float fh = clampf(h->fh, 100.0f, 0.4f * fs);
    hfiWh   = MCF_TWO_PI * fh;
    const float a = 0.2f;                                     /* high-pass corner (each of two sections) = carrier / 5 */
    hfiKHp     = hfiWh * a * MCF_TS;
    hfiKLp     = minf(0.25f * hfiWh * MCF_TS, 0.5f);          /* demodulation low-pass = carrier / 4  */
    hfiKInv    = (absf(hfiDelta) > 1.0e-3f) ? (1.0f / (2.0f * hfiDelta * ld)) : 0.0f;

    /* the demodulation filters sit inside the PLL loop: keep the loop well below the carrier */
    const float wn = clampf(h->pllBw, 20.0f, (h->injMode == 1u) ? (0.03f * hfiWh) : 1000.0f);
    const float z  = clampf(h->pllZeta, 0.3f, 3.0f);
    hfiKp = 2.0f * z * wn;
    hfiKi = wn * wn;
    /* a type-2 PLL follows an acceleration a with the angle error a / wn^2: keep it below ~0.15 rad (the HFI noise is large) */
    hfiAccelMech = (mcf.mot.polePairs > 0.5f) ? (0.15f * wn * wn / mcf.mot.polePairs) : 0.0f;
}

static void HfiOutputsIdle(void)
{
    volatile MCF_HFI *h = &mcf.hfi;
    h->pulseOn = 0u;
    h->pulseVnow = 0.0f;
    h->vInj = 0.0f;
}

/* entry into an active control state, and whenever the mode is left */
static void HfiReset(void)
{
    volatile MCF_HFI *h = &mcf.hfi;
    h->state = MCF_HFI_IDLE;
    h->error = MCF_HFI_ERR_NONE;
    h->theta = 0.0f;  h->omega = 0.0f;  h->rpm = 0.0f;
    h->err = 0.0f;  h->errF = 0.0f;  h->iqHf = 0.0f;
    HfiOutputsIdle();
    hfiIdRamp = 0.0f; hfiIqRamp = 0.0f;
}

static void HfiFail(uint16_t code)
{
    mcf.hfi.error = code;
    mcf.hfi.state = MCF_HFI_FAIL;
    HfiOutputsIdle();
}

static void HfiPulseBegin(uint16_t state)
{
    mcf.hfi.state = state;
    hfiK = 0u;  hfiC = 0u;  hfiPeak = 0.0f;
    hfiSumA = 0.0f; hfiZi = 0.0f; hfiZr = 0.0f;
}

/* one control cycle of the pulse sequence.  Every pulse is bipolar (+v for n cycles, -v for n cycles: the current
 * returns to ~0), followed by settleCycles of zero voltage.  The current rise along the pulse direction is the
 * largest value of  (i - i_before) . u  in the cycles n ... n+2 (covers a measurement delay of one or two cycles).
 * It is proportional to u L^-1 u = Sigma + Delta cos(2 (phi - theta_d)): largest along the d axis if Ld < Lq.     */
static void HfiPulseStep(bool polarity)
{
    static MCF_AB   hfiI0;                  /* current before the pulse (baseline)                                   */
    volatile MCF_HFI *h = &mcf.hfi;
    const MCF_AB *i = &mcf.meas.iab;

    uint16_t n = polarity ? h->polCycles : h->pulseCycles;
    n = (n < 1u) ? 1u : ((n > 20u) ? 20u : n);
    uint16_t settle = h->settleCycles;
    settle = (settle < 4u) ? 4u : ((settle > 2000u) ? 2000u : settle);
    const float vmaxP = 0.5f * MCF_VLIM_PER_VDC * mcf.meas.vdc;
    const float v = clampf(polarity ? h->polV : h->pulseV, 0.0f, vmaxP);

    const float phi = polarity ? wrapPi(h->thetaDet + (((hfiK & 1u) != 0u) ? MCF_PI_VAL : 0.0f))
                               : (-MCF_PI_VAL + ((float)hfiK * (MCF_TWO_PI / (float)MCF_HFI_NDIR)));
    MCF_SINCOS u;
    sincosOf(phi, &u);

    if ((absf(i->alpha) > h->pulseIMax) || (absf(i->beta) > h->pulseIMax))
    {
        HfiFail(MCF_HFI_ERR_PULSE_CURRENT);
    }
    else
    {
        if (hfiC == 0u)
        {
            hfiI0 = *i;
            hfiPeak = 0.0f;
        }
        if ((hfiC >= n) && (hfiC <= (n + 2u)))
        {
            const float a = ((i->alpha - hfiI0.alpha) * u.cos) + ((i->beta - hfiI0.beta) * u.sin);
            if (a > hfiPeak) { hfiPeak = a; }
        }

        h->pulseOn   = 1u;
        h->pulseVnow = (hfiC < n) ? v : ((hfiC < (2u * n)) ? -v : 0.0f);
        mcf.ctl.theta = phi;

        hfiC++;
        if (hfiC >= (uint16_t)((2u * n) + settle))
        {
            /* pulse pair finished */
            hfiC = 0u;
            if (!polarity)
            {
                (&h->scanA0)[hfiK] = hfiPeak;                       /* scanA0 ... scanA11 are consecutive floats */
                hfiZr  += hfiPeak * cosf(2.0f * phi);
                hfiZi  += hfiPeak * sinf(2.0f * phi);
                hfiSumA += hfiPeak;
                hfiK++;
                if (hfiK >= (uint16_t)MCF_HFI_NDIR)
                {
                    /* all directions measured: axis of the largest current = 0.5 * arg(sum A e^{j 2 phi}) */
                    const float axis  = 0.5f * atan2f(hfiZi, hfiZr);
                    const float zAbs  = sqrtPos((hfiZr * hfiZr) + (hfiZi * hfiZi));
                    h->aniso = (hfiSumA > 1.0e-6f) ? (2.0f * zAbs / hfiSumA) : 0.0f;
                    const float need = (h->anisoExp > 0.0f) ? (0.3f * h->anisoExp) : 0.02f;
                    if (!(h->aniso >= need))
                    {
                        HfiFail(MCF_HFI_ERR_NO_SALIENCY);
                    }
                    else
                    {
                        /* Ld < Lq: the current is largest along d;  Ld > Lq: along q */
                        h->thetaDet = wrapPi((hfiDelta >= 0.0f) ? axis : (axis - (0.5f * MCF_PI_VAL)));
                        h->polA1 = 0.0f; h->polA0 = 0.0f;
                        HfiPulseBegin(MCF_HFI_POLARITY);
                    }
                }
            }
            else
            {
                (&h->polA0)[hfiK & 1u] += hfiPeak;                  /* the +d / -d pulse pairs are repeated and summed: the contrast is only 1 ... 3 % */
                hfiK++;
                if (hfiK >= (2u * MCF_HFI_POL_REPEAT))
                {
                    const float s = h->polA0 + h->polA1;
                    h->polMetric = (s > 1.0e-6f) ? ((h->polA0 - h->polA1) / s) : 0.0f;
                    if (!(absf(h->polMetric) >= h->polMin))
                    {
                        HfiFail(MCF_HFI_ERR_POLARITY);
                    }
                    else
                    {
                        /* the positive d pulse adds to the magnet flux: more saturation, less inductance, more current */
                        bool flip = (h->polMetric < 0.0f);
                        if (h->polInvert != 0u) { flip = !flip; }
                        if (flip) { h->thetaDet = wrapPi(h->thetaDet + MCF_PI_VAL); }
                        h->theta = h->thetaDet;
                        /* hand over to the observer */
                        h->pulseOn = 0u;
                        h->pulseVnow = 0.0f;
                        mcf.ctl.piW.integ = 0.0f; mcf.ctl.piQ.integ = 0.0f; mcf.ctl.piD.integ = 0.0f;
                        hfiI2 = *i; hfiI1 = hfiI2;
                        hfiPh = 0.0f;  hfiIdLp2 = 0.0f; hfiIdLp = 0.0f; hfiIqLp2 = 0.0f; hfiIqLp = 0.0f;  hfiDen = 0.0f; hfiNum = 0.0f;  hfiSq = 1;
                        hfiIdRamp = 0.0f; hfiIqRamp = 0.0f;
                        h->omega = 0.0f;
                        mcf.ctl.omegaCmd = 0.0f;
                        h->state = MCF_HFI_RUN;
                    }
                }
            }
        }
    }
}

/* HF injection + demodulation + PLL, one call per control cycle (state RUN) */
static void HfiTrack(void)
{
    volatile MCF_HFI *h = &mcf.hfi;
    const float ts = MCF_TS;
    const MCF_AB i0 = mcf.meas.iab;                          /* i[k] */

    const float vh = clampf(h->vh, 0.0f, 0.4f * MCF_VLIM_PER_VDC * mcf.meas.vdc);
    if (absf(hfiDelta) < 1.0e-3f)
    {
        HfiFail(MCF_HFI_ERR_PARAM);
    }
    else
    {
        float epsN;                                              /* ~ sin(2 * angle error) */
        if (h->injMode == 0u)
        {
            /* square wave: v[k] = s_k vh with s alternating every control cycle (half the PWM frequency).  The current is sampled
             * in the middle of the voltage period, so this Nyquist signal reaches the measurement attenuated (about 10 % on
             * the MCLV-48V-300W) and with a board-dependent delay and sign.  Therefore: first difference of the current (the
             * slow torque current drops out) times the injection sign, low-passed in the estimated q and d axis; the RATIO
             * r = Delta sin 2e / (Sigma + Delta cos 2e) does not depend on amplitude, delay or sign of that response. */
            hfiSq = (int16_t)(-hfiSq);
            const float s  = (float)hfiSq;
            const float da = i0.alpha - hfiI1.alpha;
            const float db = i0.beta  - hfiI1.beta;
            const float yd = ( (da * hfiScOld.cos) + (db * hfiScOld.sin)) * s;
            const float yq = ((-da * hfiScOld.sin) + (db * hfiScOld.cos)) * s;
            hfiNum += MCF_HFI_SQ_K_LP  * (yq - hfiNum);
            hfiDen += MCF_HFI_SQ_K_DEN * (yd - hfiDen);
            h->iqHf = hfiNum;
            epsN    = (absf(hfiDen) > MCF_HFI_SQ_DEN_MIN) ? (2.0f * hfiNum / hfiDen * hfiKInv) : 0.0f;
            h->vInj = s * vh;
        }
        else
        {
            /* sine: q and d HF currents (second-order high-pass: the torque current and its ramps are removed), the
             * correlation of the two normalised by the d power gives  r = Delta sin 2e / (Sigma + Delta cos 2e),
             * independent of the carrier phase, amplitude and filter delays */
            hfiPh += hfiWh * ts;
            if (hfiPh > MCF_TWO_PI) { hfiPh -= MCF_TWO_PI; }
            const float iq = (-i0.alpha * hfiScOld.sin) + (i0.beta * hfiScOld.cos);
            const float id =  (i0.alpha * hfiScOld.cos) + (i0.beta * hfiScOld.sin);
            float h1 = iq - hfiIqLp;   hfiIqLp += hfiKHp * h1;
            const float hpq = h1 - hfiIqLp2;   hfiIqLp2 += hfiKHp * hpq;
            h1 = id - hfiIdLp;         hfiIdLp += hfiKHp * h1;
            const float hpd = h1 - hfiIdLp2;   hfiIdLp2 += hfiKHp * hpd;
            hfiNum += hfiKLp * ((hpq * hpd) - hfiNum);
            hfiDen += hfiKLp * ((hpd * hpd) - hfiDen);
            h->iqHf = hpq;
            epsN    = (hfiDen > 1.0e-5f) ? (2.0f * hfiNum / hfiDen * hfiKInv) : 0.0f;
            h->vInj = vh * sinf(hfiPh);
        }
        epsN = clampf(epsN, -1.0f, 1.0f);

        /* PLL: angle error (small-signal) = 0.5 * epsN, minus the cross-saturation shift of the saliency axis */
        float err = (0.5f * epsN) - (h->csComp * mcf.ctl.idqRef.q);
        h->err  = err;
        h->errF += (MCF_TS * 200.0f) * (absf(err) - h->errF);
        h->omega += hfiKi * err * ts;
        h->theta  = wrapPi(h->theta + ((h->omega + (hfiKp * err)) * ts));

        h->rpm = h->omega * rpmPerEl;
        if (absf(h->rpm) > (1.5f * h->maxRpm))                     /* the torque is tapered at maxRpm: this is lost control */
        {
            HfiFail(MCF_HFI_ERR_SPEED);
        }
        else
        {
            mcf.ctl.theta = h->theta;

            /* current command: slewed torque current, or the speed loop (1 kHz, in ActiveStep) */
            const float imax = mcf.mot.iqMax;
            const float step = h->iSlew * ts;
            if (h->speedLoop == 0u)
            {
                float iqT = clampf(h->iqCmd, -imax, imax);
                if ((h->rpm * iqT) > 0.0f)                           /* speed limit: no more torque in the direction of rotation */
                {
                    iqT *= clampf((1.0f - (absf(h->rpm) / h->maxRpm)) * 5.0f, 0.0f, 1.0f);
                }
                hfiIqRamp += clampf(iqT - hfiIqRamp, -step, step);
                hfiIdRamp += clampf(clampf(h->idCmd, -imax, imax) - hfiIdRamp, -step, step);
                mcf.ctl.idqRef.q = hfiIqRamp;
                mcf.ctl.idqRef.d = hfiIdRamp;
            }
            else
            {
                mcf.ctl.direction = (h->speedCmdRpm < 0.0f) ? -1 : 1;
            }

            hfiI2 = hfiI1;  hfiI1 = i0;
        }
    }
}

/* one control cycle in HFI mode: replaces estimator and startup */
static void HfiStep(void)
{
    volatile MCF_HFI *h = &mcf.hfi;

    /* sin / cos of the angle two cycles ago: mcf.ctl.sc still holds the previous cycle's, hfiScOld its predecessor */
    const MCF_SINCOS scPrev = mcf.ctl.sc;

    if (h->run == 0u)
    {
        if (h->state != (uint16_t)MCF_HFI_IDLE) { HfiOutputsIdle(); h->state = MCF_HFI_IDLE; h->error = MCF_HFI_ERR_NONE; }
        h->omega = 0.0f;  h->rpm = 0.0f;
        hfiIdRamp = 0.0f; hfiIqRamp = 0.0f;
        mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
        mcf.ctl.theta = h->theta;
    }
    else
    {
        switch (h->state)
        {
        case MCF_HFI_IDLE:
            mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
            if (h->initDetect != 0u)
            {
                if (!(mcf.meas.vdc > MCF_VDC_UNDERVOLTAGE)) { break; }
                HfiPulseBegin(MCF_HFI_SCAN);
                mcf.ctl.theta = h->theta;
            }
            else
            {
                h->theta = wrapPi(h->thetaInit);
                h->thetaDet = h->theta;
                mcf.ctl.piW.integ = 0.0f; mcf.ctl.piQ.integ = 0.0f; mcf.ctl.piD.integ = 0.0f;
                hfiI2 = mcf.meas.iab; hfiI1 = hfiI2;
                hfiPh = 0.0f;  hfiIdLp2 = 0.0f; hfiIdLp = 0.0f; hfiIqLp2 = 0.0f; hfiIqLp = 0.0f;  hfiDen = 0.0f; hfiNum = 0.0f;  hfiSq = 1;
                hfiIdRamp = 0.0f; hfiIqRamp = 0.0f;
                h->omega = 0.0f;
                mcf.ctl.omegaCmd = 0.0f;
                h->state = MCF_HFI_RUN;
            }
            break;
        case MCF_HFI_SCAN:
            mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
            HfiPulseStep(false);
            break;
        case MCF_HFI_POLARITY:
            mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
            HfiPulseStep(true);
            break;
        case MCF_HFI_RUN:
            HfiTrack();
            break;
        default:                                             /* FAIL: stays until run = 0 */
            mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
            h->omega = 0.0f;  h->rpm = 0.0f;
            mcf.ctl.theta = h->theta;
            break;
        }
    }

    hfiScOld = scPrev;
    mcf.est.theta = h->theta;                                /* the rest of the firmware (monitor, speed loop) sees the HFI observer */
    mcf.est.omega = h->omega;
}

/* ------------------------------------------------------------------ */
/* Hall-sensor rotor position (mcf.test.operatingMode = MCF_OM_HALL)    */
/* ------------------------------------------------------------------ */
#define MCF_HALL_ALIGN_TIME  1.0f    /* [s] d current holds the rotor before the sweep                           */
#define MCF_HALL_SWEEP_REV   1.5f    /* electrical revolutions of each calibration sweep                         */
#define MCF_HALL_K_OMEGA     0.35f   /* speed low-pass per transition                                            */
static uint16_t hallIdx[8];             /* Hall code -> sector index 0..5 (6 = invalid)                           */
static float    hallEdge[6]; static float hallSpan[6];
static uint16_t hallLast; static uint16_t hallRawPrev;
static uint32_t hallCnt;                /* control cycles since the last transition                               */
static float    hallOmegaF;
static float    hallIdRamp; static float hallIqRamp;
static uint16_t hallRingCode[6];  static float hallRingAng[6];  static uint16_t hallNF;
static float    hallBAng[8];  static bool hallBSeen[8];

/* Hall input port and default bits; the device pin header (mcc_generated_files/system/pins.h) may name others
 * (dsPIC33AK512MC510 DIM: Hall connector J5 on RD4/RD5/RD6).  Default: PORT C, RC6/RC7/RC8 (QEI lines J7). */
#ifndef MCF_HALL_PORT
#define MCF_HALL_PORT   PORTC
#define MCF_HALL_PIN_A  6u
#define MCF_HALL_PIN_B  7u
#define MCF_HALL_PIN_C  8u
#endif

static void HallInit(void)
{
    volatile MCF_HALL *h = &mcf.hall;
    h->magic      = MCF_HALL_MAGIC;
    h->calibrate  = 1u;
    h->pinA = MCF_HALL_PIN_A;  h->pinB = MCF_HALL_PIN_B;  h->pinC = MCF_HALL_PIN_C;
    h->iSlew      = 2000.0f;
    h->maxRpm     = 1000.0f;
    h->calCurrent = 3.0f;
    h->calRate    = 4.0f;
    h->interp     = 1u;
}

static uint16_t HallRead(void)
{
    volatile MCF_HALL *h = &mcf.hall;
    const uint32_t p = MCF_HALL_PORT;
    h->portc = (uint16_t)(p & 0xFFFFu);
    uint16_t code = (uint16_t)(((p >> (h->pinA & 31u)) & 1u) | (((p >> (h->pinB & 31u)) & 1u) << 1) | (((p >> (h->pinC & 31u)) & 1u) << 2));
    code ^= (uint16_t)(h->invert & 7u);
    h->raw = code;
    return code;
}

static void HallReset(void)
{
    volatile MCF_HALL *h = &mcf.hall;
    h->state = MCF_HALL_IDLE;
    h->error = MCF_HALL_ERR_NONE;
    h->theta = 0.0f;  h->omega = 0.0f;  h->rpm = 0.0f;  h->calTheta = 0.0f;
    hallIqRamp = 0.0f; hallIdRamp = 0.0f;
    hallOmegaF = 0.0f;
}

static void HallFail(uint16_t code)
{
    mcf.hall.error = code;
    mcf.hall.state = MCF_HALL_FAIL;
}

/* sequence / edge table (fields seq0..5, edge0..5) -> lookup tables; false when it is not usable */
static bool HallBuildTables(void)
{
    volatile MCF_HALL *h = &mcf.hall;
    const uint16_t seq[6] = { h->seq0, h->seq1, h->seq2, h->seq3, h->seq4, h->seq5 };
    const float    edg[6] = { h->edge0, h->edge1, h->edge2, h->edge3, h->edge4, h->edge5 };
    bool ok = true;

    for (uint16_t c = 0u; c < 8u; c++) { hallIdx[c] = 6u; }
    for (uint16_t k = 0u; (k < 6u) && ok; k++)
    {
        if ((seq[k] == 0u) || (seq[k] > 6u) || (hallIdx[seq[k]] != 6u)) { ok = false; }
        else { hallIdx[seq[k]] = k; }
    }
    for (uint16_t k = 0u; (k < 6u) && ok; k++)
    {
        hallEdge[k] = edg[k];
        float s = edg[(k + 1u) % 6u] - edg[k];
        for (;;)
        {
            if (!(s <= 0.0f)) { break; }
            s += MCF_TWO_PI;
        }
        for (;;)
        {
            if (!(s > MCF_TWO_PI)) { break; }
            s -= MCF_TWO_PI;
        }
        if ((s < 0.4f) || (s > 1.9f)) { ok = false; }
        else { hallSpan[k] = s; }
    }
    h->tableOk = ok ? 1u : 0u;
    return ok;
}

static float HallSectorCentre(uint16_t k)
{
    return wrapPi(hallEdge[k] + (0.5f * hallSpan[k]));
}

static void HallEnterRun(void)
{
    volatile MCF_HALL *h = &mcf.hall;
    const uint16_t code = HallRead();
    if ((code == 0u) || (code > 6u))
    {
        HallFail(MCF_HALL_ERR_INVALID);
    }
    else
    {
        hallLast = code;  hallRawPrev = code;
        h->sector = hallIdx[code];
        h->theta  = wrapPi(HallSectorCentre(hallIdx[code]) + h->offset);
        h->omega  = 0.0f;  hallOmegaF = 0.0f;  hallCnt = 0u;
        mcf.ctl.piW.integ = 0.0f; mcf.ctl.piQ.integ = 0.0f; mcf.ctl.piD.integ = 0.0f;
        mcf.ctl.omegaCmd = 0.0f;
        hallIqRamp = 0.0f; hallIdRamp = 0.0f;
        h->state = MCF_HALL_RUN;
    }
}

/* turn the calibration sweep result into the table; false when the rotor did not follow */
static bool HallCalFinish(void)
{
    bool result;

    volatile MCF_HALL *h = &mcf.hall;
    if (hallNF < 6u)
    {
        result = false;
    }
    else
    {
        uint16_t seq[6];  float edg[6];
        for (uint16_t k = 0u; k < 6u; k++)
        {
            const uint16_t r = (uint16_t)((hallNF + k) % 6u);        /* oldest of the last six transitions first */
            seq[k] = hallRingCode[r];
            edg[k] = hallRingAng[r];
        }
        for (uint16_t k = 0u; k < 6u; k++)
        {
            if (hallBSeen[seq[k] & 7u]) { edg[k] = wrapPi(edg[k] + (0.5f * wrapPi(hallBAng[seq[k] & 7u] - edg[k]))); }
        }
        h->seq0 = seq[0]; h->seq1 = seq[1]; h->seq2 = seq[2]; h->seq3 = seq[3]; h->seq4 = seq[4]; h->seq5 = seq[5];
        h->edge0 = edg[0]; h->edge1 = edg[1]; h->edge2 = edg[2]; h->edge3 = edg[3]; h->edge4 = edg[4]; h->edge5 = edg[5];
        result = HallBuildTables();
    }

    return result;
}

/* one control cycle in Hall mode: replaces estimator and startup */
static void HallStep(void)
{
    static float    hallSwept;
    static uint32_t hallTimer;
    volatile MCF_HALL *h = &mcf.hall;
    const float ts = MCF_TS;
    const float imax = mcf.mot.iqMax;
    const float step = h->iSlew * ts;

    if (h->run == 0u)
    {
        if (h->state != (uint16_t)MCF_HALL_IDLE) { h->state = MCF_HALL_IDLE; h->error = MCF_HALL_ERR_NONE; }
        h->omega = 0.0f;  h->rpm = 0.0f;
        hallIqRamp = 0.0f; hallIdRamp = 0.0f;
        mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
        mcf.ctl.theta = h->theta;
        (void)HallRead();
    }
    else
    {
        switch (h->state)
        {
        case MCF_HALL_IDLE:
            mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
            if (!(mcf.meas.vdc > MCF_VDC_UNDERVOLTAGE)) { break; }
            if (h->calibrate != 0u)
            {
                const uint16_t c = HallRead();
                if ((c == 0u) || (c > 6u)) { HallFail(MCF_HALL_ERR_INVALID); break; }
                h->calTheta = 0.0f;  h->theta = 0.0f;  hallTimer = 0u;  hallIdRamp = 0.0f;
                hallNF = 0u;  hallSwept = 0.0f;  hallLast = c;  hallRawPrev = c;  h->edges = 0u;
                for (uint16_t k = 0u; k < 8u; k++) { hallBSeen[k] = false; }
                mcf.ctl.piW.integ = 0.0f; mcf.ctl.piQ.integ = 0.0f; mcf.ctl.piD.integ = 0.0f;
                h->state = MCF_HALL_ALIGN;
            }
            else if (HallBuildTables()) { HallEnterRun(); }
            else { HallFail(MCF_HALL_ERR_NO_TABLE); }
            break;

        case MCF_HALL_ALIGN:
            hallIdRamp += clampf(h->calCurrent - hallIdRamp, -h->calCurrent * 2.0f * ts, h->calCurrent * 2.0f * ts);
            mcf.ctl.idqRef.d = hallIdRamp;  mcf.ctl.idqRef.q = 0.0f;
            mcf.ctl.theta = 0.0f;
            if (++hallTimer >= (uint32_t)(MCF_HALL_ALIGN_TIME / ts)) { hallTimer = 0u; hallSwept = 0.0f; h->state = MCF_HALL_CAL_FWD; }
            break;

        case MCF_HALL_CAL_FWD:
        case MCF_HALL_CAL_BWD:
        {
            const bool fwd = (h->state == (uint16_t)MCF_HALL_CAL_FWD);
            const float rate = clampf(h->calRate, 0.5f, 20.0f);
            mcf.ctl.idqRef.d = hallIdRamp;  mcf.ctl.idqRef.q = 0.0f;
            h->calTheta = wrapPi(h->calTheta + ((fwd ? rate : -rate) * ts));
            hallSwept  += rate * ts;
            mcf.ctl.theta = h->calTheta;
            h->theta = h->calTheta;
            h->omega = fwd ? rate : -rate;

            const uint16_t raw = HallRead();
            if ((raw == 0u) || (raw > 6u)) { HallFail(MCF_HALL_ERR_INVALID); break; }
            if ((raw == hallRawPrev) && (raw != hallLast))        /* two equal samples in a row: a real transition */
            {
                if (fwd)
                {
                    hallRingCode[hallNF % 6u] = raw;  hallRingAng[hallNF % 6u] = h->calTheta;  hallNF++;
                }
                else
                {
                    hallBAng[hallLast & 7u] = h->calTheta;  hallBSeen[hallLast & 7u] = true;
                }
                hallLast = raw;  h->edges++;
            }
            hallRawPrev = raw;

            if (hallSwept >= (MCF_HALL_SWEEP_REV * MCF_TWO_PI))
            {
                hallSwept = 0.0f;
                if (fwd) { h->state = MCF_HALL_CAL_BWD; }
                else
                {
                    h->omega = 0.0f;
                    if (HallCalFinish()) { HallEnterRun(); } else { HallFail(MCF_HALL_ERR_CAL); }
                }
            }
            break;
        }

        case MCF_HALL_RUN:
        {
            const uint16_t raw = HallRead();
            if ((raw == 0u) || (raw > 6u)) { HallFail(MCF_HALL_ERR_INVALID); break; }
            if ((raw == hallRawPrev) && (raw != hallLast))
            {
                const uint16_t i = hallIdx[raw]; const uint16_t il = hallIdx[hallLast];
                const uint16_t d = (uint16_t)((i + 6u - il) % 6u);
                if ((d != 1u) && (d != 5u)) { HallFail(MCF_HALL_ERR_SEQUENCE); break; }
                const float dir = (d == 1u) ? 1.0f : -1.0f;
                const float edgeAng = (d == 1u) ? hallEdge[i] : hallEdge[il];
                if ((hallCnt > 0u) && (hallCnt < (uint32_t)(2.0f / ts)))
                {
                    const uint32_t cycles = hallCnt + 1u;
        const float w = dir * hallSpan[il] / ((float)cycles * ts);   /* + 1: the cycle of this transition */
                    hallOmegaF += MCF_HALL_K_OMEGA * (w - hallOmegaF);
                }
                h->theta = wrapPi(edgeAng + h->offset);
                h->sector = i;
                hallLast = raw;  hallCnt = 0u;  h->edges++;
            }
            else if (hallCnt < 0xFFFFFFF0u) { hallCnt++; }
            else
            {
                /* no action */
            }
            hallRawPrev = raw;

            /* speed that fits the time since the last transition: it cannot pass the next boundary */
            const uint16_t k = hallIdx[hallLast];
            const float elapsed = (float)hallCnt * ts;
            if ((elapsed > 0.0f) && ((absf(hallOmegaF) * elapsed) > hallSpan[k]))
            {
                hallOmegaF = ((hallOmegaF > 0.0f) ? 1.0f : -1.0f) * hallSpan[k] / elapsed;
            }
            if (absf(hallOmegaF) < 1.0f) { hallOmegaF = 0.0f; }
            h->omega = hallOmegaF;
            h->rpm   = h->omega * rpmPerEl;
            if (absf(h->rpm) > (1.5f * h->maxRpm)) { HallFail(MCF_HALL_ERR_SPEED); break; }

            if ((h->interp != 0u) && (hallOmegaF != 0.0f))
            {
                float rel = wrapPi(h->theta - h->offset - hallEdge[k]) + (hallOmegaF * ts);
                rel = clampf(rel, 0.0f, hallSpan[k]);
                h->theta = wrapPi(hallEdge[k] + rel + h->offset);
            }
            else if (hallOmegaF == 0.0f)
            {
                h->theta = wrapPi(HallSectorCentre(k) + h->offset);
            }
            else
            {
                /* no action */
            }
            mcf.ctl.theta = h->theta;

            if (h->speedLoop == 0u)
            {
                float iqT = clampf(h->iqCmd, -imax, imax);
                if ((h->rpm * iqT) > 0.0f)
                {
                    iqT *= clampf((1.0f - (absf(h->rpm) / h->maxRpm)) * 5.0f, 0.0f, 1.0f);
                }
                hallIqRamp += clampf(iqT - hallIqRamp, -step, step);
                hallIdRamp += clampf(clampf(h->idCmd, -imax, imax) - hallIdRamp, -step, step);
                mcf.ctl.idqRef.q = hallIqRamp;
                mcf.ctl.idqRef.d = hallIdRamp;
            }
            else
            {
                mcf.ctl.direction = (h->speedCmdRpm < 0.0f) ? -1 : 1;
            }
            break;
        }

        default:                                             /* FAIL: stays until run = 0 */
            mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
            h->omega = 0.0f;  h->rpm = 0.0f;
            mcf.ctl.theta = h->theta;
            (void)HallRead();
            break;
        }
    }

    mcf.est.theta = h->theta;
    mcf.est.omega = h->omega;
}

/* ------------------------------------------------------------------ */
/* Quadrature-encoder rotor position (mcf.test.operatingMode = MCF_OM_QEI) */
/* ------------------------------------------------------------------ */
#define MCF_QEI_ALIGN_TIME   1.0f    /* [s] d current holds the rotor before the direction sweep                 */
#define MCF_QEI_SWEEP        1.5707963f   /* [rad el] forward sweep of the direction check, then back to 0       */
#define MCF_QEI_SETTLE_TIME  0.5f    /* [s] rotor settles at electrical angle 0 before the zero count is taken   */
static uint32_t qeiPosPrev;
static uint16_t qeiCnt;
static float    qeiOmegaF;
static float    qeiIdRamp; static float qeiIqRamp;
static int32_t  qeiAcc;               /* multi-turn position count since the start of the run */
static uint32_t qeiPosLast;
static bool     qeiPosLoopPrev;
static float    qeiSpeedRef;

#define MCF_QEI_POS_DECEL    0.7f    /* part of the speed-command ramp (decelMech) the approach is planned with  */
#define MCF_QEI_POS_DIR_RPM  5.0f    /* [rpm] above it the measured speed tells driving from braking             */

/* 1 kHz position PID -> speed command [rpm mech]; the same law as PosStep() of the generated firmware (MC_tuner/fw_template/
 * mcf_motor.c) - keep both alike, so that the gains found here fit there */
static float QeiPosStep(void)
{
    static float    qeiPosCmdPrev;
    volatile MCF_QEI *q = &mcf.qei;
    if (!qeiPosLoopPrev)                                       /* enabling holds the present position */
    {
        qeiPosCmdPrev = q->posAct; q->posCmd = qeiPosCmdPrev;
        q->posInteg = 0.0f;  q->posErr = 0.0f;
    }
    const bool fixedCmd = (q->posCmd == qeiPosCmdPrev);        /* target at rest */
    qeiPosCmdPrev = q->posCmd;

    float e = q->posCmd - q->posAct;
    q->inPos = ((absf(e) * (float)q->cprApplied) < 360.0f) ? 1u : 0u;
    if (q->inPos != 0u) { e = 0.0f; }                              /* finer than the encoder resolves: no hunting */
    if (fixedCmd && ((q->inPos != 0u) || ((e * q->posErr) < 0.0f))) { q->posInteg = 0.0f; }   /* a fixed target is reached */
    q->posErr = e;

    /* speed limit; far from the target also the speed the deceleration ramp can still take away */
    float lim = minf(q->posSpeedMax, q->maxRpm);
    if (q->posKp > 0.01f)
    {
        const float a    = MCF_QEI_POS_DECEL * mcf.mot.decelMech * (360.0f / MCF_TWO_PI);    /* deg/s^2 */
        const float eLin = a / (q->posKp * q->posKp);
        const float ea   = absf(e);
        if (ea > eLin) { lim = minf(lim, sqrtPos(2.0f * a * (ea - (0.5f * eLin))) * (60.0f / 360.0f)); }
    }

    /* deg * 1/s -> rev/s -> rpm */
    const float i = clampf(q->posInteg + (q->posKi * e * MCF_VEL_TS * (60.0f / 360.0f)), -lim, lim);
    float out = (q->posKp * e * (60.0f / 360.0f)) + i - (q->posKd * q->rpm);
    if (out > lim)       { out =  lim; if (e < 0.0f) { q->posInteg = i; } }    /* conditional integration (anti-windup) */
    else if (out < -lim) { out = -lim; if (e > 0.0f) { q->posInteg = i; } }
    else                 { q->posInteg = i; }
    return out;
}

static void QeiInit(void)
{
    volatile MCF_QEI *q = &mcf.qei;
    q->magic       = MCF_QEI_MAGIC;
    q->calibrate   = 1u;
    q->cpr         = 4000u;
    q->dir         = 1;
    q->speedCycles = 100u;
    q->speedFilt   = 0.4f;
    q->posKp       = 10.0f;
    q->posSpeedMax = 500.0f;
    q->iSlew       = 2000.0f;
    q->maxRpm      = 1000.0f;
    q->calCurrent  = 3.0f;
    q->calRate     = 4.0f;
}

static void QeiReset(void)
{
    volatile MCF_QEI *q = &mcf.qei;
    q->state = MCF_QEI_IDLE;
    q->error = MCF_QEI_ERR_NONE;
    q->theta = 0.0f;  q->omega = 0.0f;  q->rpm = 0.0f;  q->calTheta = 0.0f;
    qeiIqRamp = 0.0f; qeiIdRamp = 0.0f;
    qeiOmegaF = 0.0f;
}

static void QeiFail(uint16_t code)
{
    mcf.qei.error = code;
    mcf.qei.state = MCF_QEI_FAIL;
}

/* 1 kHz: decoder settings (only while no run is active), position monitor, index capture */
static void QeiParUpdate(void)
{
    volatile MCF_QEI *q = &mcf.qei;
    if ((q->state == (uint16_t)MCF_QEI_IDLE) || (q->state == (uint16_t)MCF_QEI_FAIL))
    {
        const uint32_t cpr = q->cpr;
        if ((cpr >= 4u) && (cpr <= 65535u) && (cpr != q->cprApplied))
        {
            MCC_QEI_Disable();
            HAL_QEI_CountsPerRevolutionSet(cpr);
            MCC_QEI_PositionCountWrite(0u);
            HAL_QEI_Enable();
            q->cprApplied = cpr;
        }
        const bool swap = (q->swapAB != 0u);
        if (MCC_QEI_PhaseInputSwappedGet() != swap) { MCC_QEI_PhaseInputSwappedSet(swap); }
        if (q->useIndex != 0u) { MCC_QEI_PositionCaptureEnable(); } else { MCC_QEI_PositionCaptureDisable(); }
    }
    q->pos = (uint32_t)HAL_QEI_PositionCountGet();
    q->idxPos = (uint32_t)HAL_QEI_PositionCaptureGet();
}

/* encoder angle from the position count: dir * (pos - zero) / cpr * 2 pi * pp + offset */
static float QeiAngle(uint32_t pos, uint16_t pp)
{
    volatile MCF_QEI *q = &mcf.qei;
    const uint32_t cpr = q->cprApplied;
    const uint32_t zero = q->zero % cpr;
    const uint32_t rel = (pos >= zero) ? (pos - zero) : (pos + cpr - zero);
    float frac = (float)rel / (float)cpr;
    if (q->dir < 0) { frac = 1.0f - frac; }
    float phase = frac * (float)pp;
    phase -= floorf(phase);
    float th = phase * MCF_TWO_PI;
    if (th > MCF_PI_VAL) { th -= MCF_TWO_PI; }
    return wrapPi(th + q->offset);
}

static void QeiEnterRun(uint16_t pp)
{
    volatile MCF_QEI *q = &mcf.qei;
    const uint32_t pos = (uint32_t)HAL_QEI_PositionCountGet();
    q->pos = pos;
    q->theta = QeiAngle(pos, pp);
    q->omega = 0.0f;  qeiOmegaF = 0.0f;
    qeiPosPrev = pos;  qeiCnt = 0u;
    mcf.ctl.piW.integ = 0.0f; mcf.ctl.piQ.integ = 0.0f; mcf.ctl.piD.integ = 0.0f;
    mcf.ctl.omegaCmd = 0.0f;
    qeiIqRamp = 0.0f; qeiIdRamp = 0.0f;
    qeiAcc = 0;  qeiPosLast = pos;  qeiPosLoopPrev = false;  qeiSpeedRef = 0.0f;
    q->posAct = 0.0f;  q->posErr = 0.0f;  q->posInteg = 0.0f;  q->inPos = 0u;  q->posCmd = 0.0f;  q->speedRef = 0.0f;
    q->state = MCF_QEI_RUN;
}

/* signed position difference, wrapped to +-cpr/2 */
static int32_t QeiDelta(uint32_t a, uint32_t b)
{
    const int32_t cpr = (int32_t)mcf.qei.cprApplied;
    int32_t d = (int32_t)a - (int32_t)b;
    if (d > (cpr / 2)) { d -= cpr; }
    else if (d < -(cpr / 2)) { d += cpr; }
    else
    {
        /* no action */
    }
    return d;
}

/* one control cycle in encoder mode: replaces estimator and startup */
static void QeiStep(void)
{
    static bool     qeiBack;
    static uint32_t qeiPos0;
    static float    qeiSwept;
    static uint32_t qeiTimer;
    volatile MCF_QEI *q = &mcf.qei;
    const float ts = MCF_TS;
    const float imax = mcf.mot.iqMax;
    const float step = q->iSlew * ts;
    const uint16_t pp = (uint16_t)(mcf.mot.polePairs + 0.5f);
    const uint32_t pos = (uint32_t)HAL_QEI_PositionCountGet();

    if (q->run == 0u)
    {
        if (q->state != (uint16_t)MCF_QEI_IDLE) { q->state = MCF_QEI_IDLE; q->error = MCF_QEI_ERR_NONE; }
        q->omega = 0.0f;  q->rpm = 0.0f;
        qeiIqRamp = 0.0f; qeiIdRamp = 0.0f;
        mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
        mcf.ctl.theta = q->theta;
    }
    else
    {
        switch (q->state)
        {
        case MCF_QEI_IDLE:
            mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
            if (!(mcf.meas.vdc > MCF_VDC_UNDERVOLTAGE)) { break; }
            if ((pp == 0u) || (q->cprApplied < 4u) || (q->cprApplied != q->cpr)) { QeiFail(MCF_QEI_ERR_PARAM); break; }
            if (q->calibrate != 0u)
            {
                q->calTheta = 0.0f;  q->theta = 0.0f;  qeiTimer = 0u;  qeiIdRamp = 0.0f;  qeiSwept = 0.0f;  qeiBack = false;
                q->zeroOk = 0u;
                mcf.ctl.piW.integ = 0.0f; mcf.ctl.piQ.integ = 0.0f; mcf.ctl.piD.integ = 0.0f;
                q->state = MCF_QEI_ALIGN;
            }
            else if (q->zeroOk != 0u) { QeiEnterRun(pp); }
            else { QeiFail(MCF_QEI_ERR_NO_ZERO); }
            break;

        case MCF_QEI_ALIGN:
            qeiIdRamp += clampf(q->calCurrent - qeiIdRamp, -q->calCurrent * 2.0f * ts, q->calCurrent * 2.0f * ts);
            mcf.ctl.idqRef.d = qeiIdRamp;  mcf.ctl.idqRef.q = 0.0f;
            mcf.ctl.theta = 0.0f;
            if (++qeiTimer >= (uint32_t)(MCF_QEI_ALIGN_TIME / ts))
            {
                qeiTimer = 0u;  qeiSwept = 0.0f;  qeiPos0 = pos;
                q->state = MCF_QEI_CAL_DIR;
            }
            break;

        case MCF_QEI_CAL_DIR:
        {
            const float rate = clampf(q->calRate, 0.5f, 20.0f);
            mcf.ctl.idqRef.d = qeiIdRamp;  mcf.ctl.idqRef.q = 0.0f;
            q->calTheta = wrapPi(q->calTheta + (rate * ts));
            qeiSwept += rate * ts;
            mcf.ctl.theta = q->calTheta;
            q->theta = q->calTheta;
            if (qeiSwept >= MCF_QEI_SWEEP)
            {
                const int32_t d = QeiDelta(pos, qeiPos0);
                const float expected = (float)q->cprApplied / (4.0f * (float)pp);
                const float mag = (float)((d < 0) ? -d : d);
                q->ratio = mag / expected;
                if (mag < 2.0f) { QeiFail(MCF_QEI_ERR_NO_MOVE); break; }
                if ((q->ratio < 0.7f) || (q->ratio > 1.3f)) { QeiFail(MCF_QEI_ERR_RATIO); break; }
                q->dir = (d > 0) ? 1 : -1;
                qeiBack = true;  qeiSwept = 0.0f;  qeiTimer = 0u;
                q->state = MCF_QEI_SETTLE;
            }
            break;
        }

        case MCF_QEI_SETTLE:
        {
            const float rate = clampf(q->calRate, 0.5f, 20.0f);
            mcf.ctl.idqRef.d = qeiIdRamp;  mcf.ctl.idqRef.q = 0.0f;
            if (qeiBack)
            {
                q->calTheta = wrapPi(q->calTheta - (rate * ts));
                qeiSwept += rate * ts;
                if (qeiSwept >= MCF_QEI_SWEEP) { q->calTheta = 0.0f; qeiBack = false; qeiTimer = 0u; }
            }
            else if (++qeiTimer >= (uint32_t)(MCF_QEI_SETTLE_TIME / ts))
            {
                q->zero = pos;  q->zeroOk = 1u;
                QeiEnterRun(pp);
                break;
            }
            else
            {
                /* no action */
            }
            mcf.ctl.theta = q->calTheta;
            q->theta = q->calTheta;
            break;
        }

        case MCF_QEI_RUN:
        {
            q->pos = pos;
            q->theta = QeiAngle(pos, pp);
            mcf.ctl.theta = q->theta;
            qeiAcc += QeiDelta(pos, qeiPosLast);                 /* multi-turn position */
            qeiPosLast = pos;
            q->posAct = (float)qeiAcc * ((q->dir < 0) ? -360.0f : 360.0f) / (float)q->cprApplied;

            const uint16_t n = (q->speedCycles < 4u) ? 4u : q->speedCycles;
            if (++qeiCnt >= n)
            {
                const float d = (float)QeiDelta(pos, qeiPosPrev);
                const float wm = ((q->dir < 0) ? -d : d) * (MCF_TWO_PI / (float)q->cprApplied) / ((float)n * ts);
                qeiOmegaF += clampf(q->speedFilt, 0.02f, 1.0f) * ((wm * (float)pp) - qeiOmegaF);
                qeiPosPrev = pos;  qeiCnt = 0u;
            }
            q->omega = qeiOmegaF;
            q->rpm   = q->omega * rpmPerEl;
            if (absf(q->rpm) > (1.5f * q->maxRpm)) { QeiFail(MCF_QEI_ERR_SPEED); break; }

            if (q->speedLoop == 0u)
            {
                float iqT = clampf(q->iqCmd, -imax, imax);
                if ((q->rpm * iqT) > 0.0f)
                {
                    iqT *= clampf((1.0f - (absf(q->rpm) / q->maxRpm)) * 5.0f, 0.0f, 1.0f);
                }
                qeiIqRamp += clampf(iqT - qeiIqRamp, -step, step);
                qeiIdRamp += clampf(clampf(q->idCmd, -imax, imax) - qeiIdRamp, -step, step);
                mcf.ctl.idqRef.q = qeiIqRamp;
                mcf.ctl.idqRef.d = qeiIdRamp;
            }
            else
            {
                /* position loop: driving or braking follows from the motion, at standstill from the command */
                const float dirRpm = ((q->posLoop != 0u) && (absf(q->rpm) > MCF_QEI_POS_DIR_RPM)) ? q->rpm : qeiSpeedRef;
                mcf.ctl.direction = (dirRpm < 0.0f) ? -1 : 1;
            }
            break;
        }

        default:                                             /* FAIL: stays until run = 0 */
            mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
            q->omega = 0.0f;  q->rpm = 0.0f;
            mcf.ctl.theta = q->theta;
            break;
        }
    }

    mcf.est.theta = q->theta;
    mcf.est.omega = q->omega;
}

/* ------------------------------------------------------------------ */
/* Velocity loop (1 kHz) and current loops (20 kHz)                    */
/* ------------------------------------------------------------------ */
static void ControlInit(void)
{
    mcf.ctl.piD.kp = MCF_KP_ID;  mcf.ctl.piD.ki = MCF_KI_ID;
    mcf.ctl.piQ.kp = MCF_KP_IQ;  mcf.ctl.piQ.ki = MCF_KI_IQ;
    mcf.ctl.piW.kp = MCF_KP_W;  mcf.ctl.piW.ki = MCF_KI_W;
    mcf.ctl.piW.outMax =  mcf.mot.iqMax;
    mcf.ctl.piW.outMin = -mcf.mot.iqMax;
}

static void ControlReset(void)
{
    mcf.ctl.piW.integ = 0.0f; mcf.ctl.piQ.integ = 0.0f; mcf.ctl.piD.integ = 0.0f;
    mcf.ctl.piW.out = 0.0f; mcf.ctl.piQ.out = 0.0f; mcf.ctl.piD.out = 0.0f;
    mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
    mcf.ctl.vdq.q = 0.0f; mcf.ctl.vdq.d = 0.0f;
    mcf.ctl.vdqCmd.q = 0.0f; mcf.ctl.vdqCmd.d = 0.0f;
    mcf.ctl.idqCmd.q = 0.0f; mcf.ctl.idqCmd.d = 0.0f;
    mcf.ctl.omegaCmd = 0.0f;
    mcf.ctl.velDiv   = 0u;
    mcf.ctl.vabApplied.beta = 0.0f; mcf.ctl.vabApplied.alpha = 0.0f;
}

static void VelocityLoop(float speedCmdRpm, float accelMechMax)
{
    /* the speed command is always limited to the configured range; a test
     * perturbation is added after the limit on purpose */
    const float vmax   = mcf.mot.speedMaxRpm;
    const float cmdRpm = clampf(speedCmdRpm, -vmax, vmax);
    const float target = (cmdRpm * elPerRpm)
                       + MCF_TestPerturbVelocity(&mcf.test);
    const float delta  = target - mcf.ctl.omegaCmd;
    const bool slowing = (mcf.ctl.omegaCmd > 0.0f) ? (delta < 0.0f) : (delta > 0.0f);
    const float aMech  = slowing ? mcf.mot.decelMech : mcf.mot.accelMech;
    const float lim    = ((accelMechMax > 0.0f) ? minf(aMech, accelMechMax) : aMech) * elPerRpm * (60.0f / MCF_TWO_PI) * MCF_VEL_TS;
    mcf.ctl.omegaCmd  += clampf(delta, -lim, lim);

    /* braking current only while the bus can absorb it, otherwise the motor coasts */
    const float iqMax    = mcf.mot.iqMax;
    const float brakeMax = mcf.sys.regenBlock ? 0.0f : iqMax;
    mcf.ctl.piW.outMax = (mcf.ctl.direction > 0) ? iqMax : brakeMax;
    mcf.ctl.piW.outMin = (mcf.ctl.direction > 0) ? -brakeMax : -iqMax;
    mcf.ctl.idqRef.q = PiStep(&mcf.ctl.piW, mcf.ctl.omegaCmd, mcf.est.omega, MCF_VEL_TS);
    mcf.ctl.idqRef.d = 0.0f;
}

static void CurrentLoop(void)
{
    const float vlim = MCF_VLIM_PER_VDC * mcf.meas.vdc;
    mcf.ctl.vLimit = vlim;

    /* HFI initial position pulses: the current loop is bypassed, a voltage pulse is applied along the angle theta */
    if (mcf.hfi.pulseOn != 0u)
    {
        mcf.ctl.idqCmd.q = 0.0f; mcf.ctl.idqCmd.d = 0.0f;
        mcf.ctl.vdqCmd.d = mcf.hfi.pulseVnow;
        mcf.ctl.vdqCmd.q = 0.0f;
        mcf.ctl.vdq = mcf.ctl.vdqCmd;
    }
    else
    {
        /* test perturbation is added to the current reference ... */
        mcf.ctl.idqCmd.d = mcf.ctl.idqRef.d + MCF_TestPerturbId(&mcf.test);
        mcf.ctl.idqCmd.q = mcf.ctl.idqRef.q + MCF_TestPerturbIq(&mcf.test) + mcf.cog.ff;

        if (mcf.sys.coastTracking)
        {
            mcf.ctl.idqCmd.q = 0.0f; mcf.ctl.idqCmd.d = 0.0f;          /* zero torque: no drive, no braking */
        }
        else if (mcf.sys.regenBlock && (mcf.sys.state == MCF_ST_RUNNING))
        {
            if ((mcf.ctl.direction > 0) ? (mcf.ctl.idqCmd.q < 0.0f) : (mcf.ctl.idqCmd.q > 0.0f))
            {
                mcf.ctl.idqCmd.q = 0.0f;
            }
        }
        else
        {
            /* no action */
        }

        if (MCF_TestCurrentLoopActive(&mcf.test))
        {
            mcf.ctl.piD.outMax =  vlim;
            mcf.ctl.piD.outMin = -vlim;
            mcf.ctl.vdqCmd.d = PiStep(&mcf.ctl.piD, mcf.ctl.idqCmd.d, mcf.meas.idq.d, MCF_TS);

            /* d-axis voltage has priority, q gets what is left of the voltage circle */
            const float vqMax = sqrtPos((vlim * vlim) - (mcf.ctl.vdqCmd.d * mcf.ctl.vdqCmd.d));
            mcf.ctl.piQ.outMax =  vqMax;
            mcf.ctl.piQ.outMin = -vqMax;
            mcf.ctl.vdqCmd.q = PiStep(&mcf.ctl.piQ, mcf.ctl.idqCmd.q, mcf.meas.idq.q, MCF_TS);
        }
        /* else: raw dq-voltage mode, vdqCmd keeps its value */

        /* ... and the voltage perturbation to the voltage command */
        mcf.ctl.vdq.d = mcf.ctl.vdqCmd.d + MCF_TestPerturbVd(&mcf.test) + mcf.hfi.vInj;     /* HFI: HF voltage in the estimated d axis */
        mcf.ctl.vdq.q = mcf.ctl.vdqCmd.q + MCF_TestPerturbVq(&mcf.test);
    }
}

/* inverse Park, SVM and PWM duty output */
static void OutputStage(void)
{
    ParkInv(&mcf.ctl.vdq, &mcf.ctl.sc, &mcf.ctl.vab);

    const float va = mcf.ctl.vab.alpha;
    const float vb = (-0.5f * mcf.ctl.vab.alpha) + (0.8660254037844f * mcf.ctl.vab.beta);
    const float vc = (-0.5f * mcf.ctl.vab.alpha) - (0.8660254037844f * mcf.ctl.vab.beta);
    mcf.ctl.vabc.a = va;  mcf.ctl.vabc.b = vb;  mcf.ctl.vabc.c = vc;

    /* dead-time compensation: add the expected inverter drop of each phase (sign of the measured phase current) */
    float dtA = 0.0f; float dtB = 0.0f; float dtC = 0.0f;
    if (mcf.dtc.volt != 0.0f)
    {
        const float invKnee = 1.0f / ((mcf.dtc.knee > 1.0e-3f) ? mcf.dtc.knee : 1.0e-3f);
        dtA = mcf.dtc.volt * clampf(mcf.meas.ia * invKnee, -1.0f, 1.0f);
        dtB = mcf.dtc.volt * clampf(mcf.meas.ib * invKnee, -1.0f, 1.0f);
        dtC = mcf.dtc.volt * clampf(mcf.meas.ic * invKnee, -1.0f, 1.0f);
    }
    mcf.dtc.va = dtA;  mcf.dtc.vb = dtB;  mcf.dtc.vc = dtC;
    const float pa = va + dtA; const float pb = vb + dtB; const float pc = vc + dtC;      /* pole voltages to be produced */

    float vmax = pa; float vmin = pa;
    if (pb > vmax) { vmax = pb; }
    if (pc > vmax) { vmax = pc; }
    if (pb < vmin) { vmin = pb; }
    if (pc < vmin) { vmin = pc; }

    /* zero-sequence injection: min/max centering, or a fixed offset (test override) */
    float vcm = 0.5f * (vmax + vmin);
    float zs  = 0.0f;
    if (MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_ZERO_SEQUENCE_MOD))
    {
        vcm = 0.0f;
        zs  = mcf.test.overrideZeroSequenceOffset;
    }

    /* DC link compensation uses the measured bus voltage unless overridden */
    float vdcComp = mcf.meas.vdc;
    if (MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_DC_LINK_COMPENSATION))
    {
        vdcComp = mcf.test.overrideVdc;
    }
    const float vdc    = (vdcComp > 5.0f) ? vdcComp : 5.0f;
    const float invVdc = 1.0f / vdc;

    const float da = clampf(0.5f + ((pa - vcm) * invVdc) + zs, MCF_DUTY_MIN, MCF_DUTY_MAX);
    const float db = clampf(0.5f + ((pb - vcm) * invVdc) + zs, MCF_DUTY_MIN, MCF_DUTY_MAX);
    const float dc = clampf(0.5f + ((pc - vcm) * invVdc) + zs, MCF_DUTY_MIN, MCF_DUTY_MAX);
    mcf.ctl.duty.a = da;  mcf.ctl.duty.b = db;  mcf.ctl.duty.c = dc;

    uint16_t counts[3];
    counts[0] = (uint16_t)(da * MCF_PWM_PERIOD_COUNTS);
    counts[1] = (uint16_t)(db * MCF_PWM_PERIOD_COUNTS);
    counts[2] = (uint16_t)(dc * MCF_PWM_PERIOD_COUNTS);
    HAL_PWM_DutyCycleRegister_Set(counts);

    /* voltage actually produced by the (clamped) duties, for the estimator; the compensation only cancels the inverter
     * drop, so it is taken out again (the estimator sees the voltage the motor gets, not the duty) */
    const float ua = ((da - 0.5f) * mcf.meas.vdc) - dtA;
    const float ub = ((db - 0.5f) * mcf.meas.vdc) - dtB;
    const float uc = ((dc - 0.5f) * mcf.meas.vdc) - dtC;
    mcf.ctl.vabApplied.alpha = ((2.0f * ua) - ub - uc) * (1.0f / 3.0f);
    mcf.ctl.vabApplied.beta  = (ub - uc) * MCF_INV_SQRT3;
}

/* one active control cycle (STARTING, RUNNING or TEST_ENABLE) */
static void ActiveStep(void)
{
    const bool running = (mcf.sys.state == MCF_ST_RUNNING) || (mcf.sys.state == MCF_ST_TEST_ENABLE);

    /* feedback path: Clarke + Park with the angle used in the previous cycle */
    ClarkeAB(mcf.meas.ia, mcf.meas.ib, &mcf.meas.iab);
    Park(&mcf.meas.iab, &mcf.ctl.sc, &mcf.meas.idq);
    mcf.meas.iMag = sqrtPos((mcf.meas.idq.d * mcf.meas.idq.d) + (mcf.meas.idq.q * mcf.meas.idq.q));

    /* HFI test mode: the angle and speed come from the high-frequency injection observer, not from the back-EMF */
    const bool hfiMode  = MCF_TestOperatingModeHfi(&mcf.test) && (mcf.hfi.magic == MCF_HFI_MAGIC);
    const bool hallMode = MCF_TestOperatingModeHall(&mcf.test) && (mcf.hall.magic == MCF_HALL_MAGIC);
    const bool qeiMode  = MCF_TestOperatingModeQei(&mcf.test) && (mcf.qei.magic == MCF_QEI_MAGIC);
    if (!hfiMode)
    {
        if ((mcf.hfi.state != (uint16_t)MCF_HFI_IDLE) || (mcf.hfi.pulseOn != 0u) || (mcf.hfi.vInj != 0.0f))
        {
            HfiReset();                                /* a mode change must not leave the injection behind */
        }
        if (!hallMode)
        {
            if (mcf.hall.state != (uint16_t)MCF_HALL_IDLE) { HallReset(); }
            if (!qeiMode)
            {
                if (mcf.qei.state != (uint16_t)MCF_QEI_IDLE) { QeiReset(); }
                EstimatorStep();
            }
        }
    }
    mcf.ctl.omegaEst = mcf.est.omega;
    MCF_CaptureTimestamp(&mcf.test, MCF_TS_ESTIMATOR_DONE);

    /* commutation: HFI observer, test override, or open-loop startup angle, or estimator angle */
    bool openLoop = (mcf.start.state < MCF_SU_TRANSITION);
    if (hfiMode)
    {
        openLoop = false;
        HfiStep();
    }
    else if (hallMode)
    {
        openLoop = false;
        HallStep();
    }
    else if (qeiMode)
    {
        openLoop = false;
        QeiStep();
    }
    else if (MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_COMMUTATION))
    {
        mcf.ctl.theta = wrapPi(mcf.ctl.theta + (MCF_TestOverrideOmega(&mcf.test, MCF_TS) * MCF_TS));
    }
    else
    {
        float iqStart = mcf.ctl.idqRef.q;
        openLoop = StartupStep(&iqStart, mcf.ctl.direction);
        if (openLoop)
        {
            mcf.start.theta = wrapPi(mcf.start.theta + (mcf.start.omega * MCF_TS));
            mcf.start.thetaError = wrapPi(mcf.start.theta - mcf.est.theta);
            mcf.ctl.theta = mcf.start.theta;
            mcf.ctl.omegaCmd = mcf.start.omega;
            mcf.ctl.idqRef.q = iqStart;
        }
        else
        {
            mcf.ctl.theta = wrapPi(mcf.est.theta + mcf.start.thetaError);
        }
    }
    sincosOf(mcf.ctl.theta, &mcf.ctl.sc);

    /* cogging compensation: only with the estimator in control (RUNNING, normal mode) */
    mcf.cog.ff = ((mcf.sys.state == MCF_ST_RUNNING) && !openLoop && MCF_TestOperatingModeNormal(&mcf.test)) ? CogStep() : 0.0f;

    /* velocity loop at 1 kHz once the estimator has taken over (NORMAL mode only) */
    if (++mcf.ctl.velDiv >= MCF_VEL_LOOP_DIV)
    {
        mcf.ctl.velDiv = 0u;
        CogSlowUpdate();
        if (running && !openLoop && MCF_TestOperatingModeNormal(&mcf.test))
        {
            VelocityLoop(mcf.ctl.speedCmdRpm, 0.0f);
        }
        else if (hfiMode && (mcf.hfi.state == (uint16_t)MCF_HFI_RUN) && (mcf.hfi.speedLoop != 0u))
        {
            VelocityLoop(clampf(mcf.hfi.speedCmdRpm, -mcf.hfi.maxRpm, mcf.hfi.maxRpm), hfiAccelMech);   /* speed loop on the HFI speed */
        }
        else if (hallMode && (mcf.hall.state == (uint16_t)MCF_HALL_RUN) && (mcf.hall.speedLoop != 0u))
        {
            VelocityLoop(clampf(mcf.hall.speedCmdRpm, -mcf.hall.maxRpm, mcf.hall.maxRpm), 0.0f);        /* speed loop on the Hall speed */
        }
        else if (qeiMode && (mcf.qei.state == (uint16_t)MCF_QEI_RUN) && (mcf.qei.speedLoop != 0u))
        {
            volatile MCF_QEI *q = &mcf.qei;
            float ref = clampf(q->speedCmdRpm, -q->maxRpm, q->maxRpm);
            if (q->posLoop != 0u) { ref = QeiPosStep(); }                      /* position PID on top of the speed loop */
            qeiPosLoopPrev = (q->posLoop != 0u);
            qeiSpeedRef = ref;
            q->speedRef = ref;
            VelocityLoop(ref, 0.0f);                                        /* speed loop on the encoder speed */
        }
        else
        {
            /* no action */
        }
    }

    CurrentLoop();
    MCF_CaptureTimestamp(&mcf.test, MCF_TS_CONTROL_DONE);
    OutputStage();
    MCF_CaptureTimestamp(&mcf.test, MCF_TS_OUTPUT_DONE);
}

/* ------------------------------------------------------------------ */
/* Supervision                                                         */
/* ------------------------------------------------------------------ */
static void EnterFault(uint16_t flags)
{
    mcf.sys.faults    |= flags;
    mcf.sys.faultsLast = mcf.sys.faults;
    mcf.sys.state      = MCF_ST_FAULT;
    mcf.sys.coastTracking = false;
    mcf.sys.runRequest = false;
    mcf.cmd.runRemote  = 0u;
    PwmAllOff();
}

static void FaultChecks(void)
{
    const MCF_STATE s = mcf.sys.state;
    uint16_t f = 0u;

    if (!((s == MCF_ST_INIT) || (s == MCF_ST_FAULT) || (s == MCF_ST_TEST_RESTART)))
    {
        const bool active = (s == MCF_ST_STARTING) || (s == MCF_ST_RUNNING) || (s == MCF_ST_TEST_ENABLE) ||
                            mcf.sys.coastTracking;

        if (HAL_PWM_FaultStatus_Get())
        {
            f |= MCF_FLT_HW_FAULT;
        }

        if (mcf.meas.vdc > MCF_VDC_OVERVOLTAGE)
        {
            f |= MCF_FLT_OVERVOLTAGE;
        }

        if (active)
        {
            if (mcf.meas.vdc < MCF_VDC_UNDERVOLTAGE)
            {
                f |= MCF_FLT_UNDERVOLTAGE;
            }

            if ((absf(mcf.meas.ia) > MCF_FAULT_I_PEAK) ||
                (absf(mcf.meas.ib) > MCF_FAULT_I_PEAK) ||
                (absf(mcf.meas.ic) > MCF_FAULT_I_PEAK))
            {
                f |= MCF_FLT_OVERCURRENT;
            }

            if (mcf.meas.iMag > MCF_FAULT_I_MAG)
            {
                const float ocLimitCycles = MCF_FAULT_I_MAG_TIME / MCF_TS;
                const uint32_t ocLimit = (uint32_t)ocLimitCycles;
                if (++mcf.sys.ocTimer >= ocLimit)
                {
                    f |= MCF_FLT_OVERCURRENT;
                }
            }
            else
            {
                mcf.sys.ocTimer = 0u;
            }
        }

        if (s == MCF_ST_RUNNING)
        {
            mcf.ctl.rpmEst = mcf.est.omega * rpmPerEl;

            if (absf(mcf.ctl.rpmEst) > mcf.mot.overspeedRpm)
            {
                f |= MCF_FLT_OVERSPEED;
            }

            if (MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_STALL_DETECTION))
            {
                mcf.sys.stallTimer = 0u;
            }
            else if (absf(mcf.est.omega) < (MCF_STALL_RATIO * absf(mcf.ctl.omegaCmd)))
            {
                const float stallLimitCycles = MCF_STALL_TIME / MCF_TS;
                const uint32_t stallLimit = (uint32_t)stallLimitCycles;
                if (++mcf.sys.stallTimer >= stallLimit)
                {
                    f |= MCF_FLT_STALL;
                }
            }
            else
            {
                mcf.sys.stallTimer = 0u;
            }
        }
        else if ((s == MCF_ST_TEST_ENABLE) && MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_COMMUTATION))
        {
            /* forced commutation: report (and limit) the speed being forced; the estimator may not be set up yet */
            mcf.ctl.rpmEst = mcf.test.overrideOmegaNow * rpmPerEl;
            if (absf(mcf.ctl.rpmEst) > mcf.mot.overspeedRpm)
            {
                f |= MCF_FLT_OVERSPEED;
            }
        }
        else if ((s == MCF_ST_TEST_ENABLE) || mcf.sys.coastTracking)
        {
            mcf.ctl.rpmEst = mcf.est.omega * rpmPerEl;
            if ((s == MCF_ST_TEST_ENABLE) && (MCF_TestOperatingModeHfi(&mcf.test) || MCF_TestOperatingModeHall(&mcf.test) || MCF_TestOperatingModeQei(&mcf.test)) && (absf(mcf.ctl.rpmEst) > mcf.mot.overspeedRpm))
            {
                f |= MCF_FLT_OVERSPEED;
            }
        }
        else
        {
            /* no action */
        }

        if (f != 0u) { EnterFault(f); }
    }
}

/* ------------------------------------------------------------------ */
/* State machine + ISR                                                 */
/* ------------------------------------------------------------------ */
static void StateMachineInitStep(void)
{
    const uint32_t t = mcf.sys.timer;
    mcf.sys.timer++;

    if (t == 0u)
    {
        PwmAllOff();
        HAL_PWM_FaultClearBegin();
        mcf.cal.sumGB = 0.0f; mcf.cal.sumGA = 0.0f; mcf.cal.sumB = 0.0f; mcf.cal.sumA = 0.0f;
        mcf.cal.count = 0u;
        mcf.cal.done  = false;
        mcf.cal.gainB = 1.0f; mcf.cal.gainA = 1.0f;
        mcf.cal.offsetB = 32768.0f; mcf.cal.offsetA = 32768.0f;
    }
    else if (t == 2u)
    {
        HAL_PWM_FaultStatus_Clear();
        HAL_PWM_FaultClearEnd();
        /* bootstrap charge: one phase at a time, 100 ISRs (5 ms) each */
        uint16_t duty[3] = { (uint16_t)MCF_PWM_PERIOD_COUNTS, (uint16_t)MCF_PWM_PERIOD_COUNTS, (uint16_t)MCF_PWM_PERIOD_COUNTS };
        HAL_PWM_UpperTransistorsOverride_Low();
        HAL_PWM_LowerTransistorsOverride_Disable();
        HAL_PWM_DutyCycle_Set(duty);
    }
    else if ((t == 3u) || (t == 102u) || (t == 202u))
    {
        const uint16_t phase = (t == 3u) ? (uint16_t)0u : ((t == 102u) ? (uint16_t)1u : (uint16_t)2u);
        static uint16_t duty[3];
        if (t == 3u) { duty[2] = (uint16_t)MCF_PWM_PERIOD_COUNTS; duty[1] = (uint16_t)MCF_PWM_PERIOD_COUNTS; duty[0] = (uint16_t)MCF_PWM_PERIOD_COUNTS; }
        const float highest = MCF_PWM_PERIOD_COUNTS - (float)HAL_PARAM_MIN_LOWER_DUTY_COUNTS;
            duty[phase] = (uint16_t)highest;
        HAL_PWM_DutyCycle_Set(duty);
    }
    else if (t == 302u)
    {
        PwmMinimalImpact();
    }
    else if ((t > 302u) && (mcf.cal.count >= MCF_OFFSET_CAL_SAMPLES) && !mcf.cal.done)
    {
        const bool fromInit = (mcf.sys.state == MCF_ST_INIT);
        CalibrationFinish();
        mcf.test.testRestartRequired = false;
        if ((mcf.sys.faults & MCF_FLT_CAL) != 0u)
        {
            EnterFault(0u);
        }
        else if (HAL_PWM_FaultStatus_Get())
        {
            EnterFault(MCF_FLT_HW_FAULT);
        }
        else
        {
            /* normal power-up ends in STOPPED, a test restart in TEST_DISABLE */
            mcf.sys.state = (fromInit && MCF_TestOperatingModeNormal(&mcf.test))
                          ? MCF_ST_STOPPED : MCF_ST_TEST_DISABLE;
            mcf.sys.timer = 0u;
        }
    }
    else
    {
        /* no action */
    }
}

/* common entry into an active control state: start from a clean slate */
static void ActiveStatesInit(bool startupEnable)
{
    mcf.ctl.direction = (mcf.ctl.speedCmdRpm < 0.0f) ? -1 : 1;
    EstimatorReset();
    ControlReset();
    HfiReset();
    HallReset();
    QeiReset();
    StartupReset(mcf.ctl.direction);
    mcf.start.enable = startupEnable;
    mcf.ctl.theta = 0.0f;
    sincosOf(mcf.ctl.theta, &mcf.ctl.sc);
    mcf.test.overrideOmegaNow = 0.0f;
    mcf.sys.stallTimer = 0u;
    mcf.sys.ocTimer    = 0u;
    PwmEnableMinDuty();
}

/* Stopping never brakes. From RUNNING the inverter stays on with id = iq = 0 so the
 * estimator follows the coasting rotor; it is released once the rotor is slow, and
 * STOPPED is only reported after a further MCF_STOP_COAST_TIME of free coasting. */
static void StopBegin(bool track)
{
    mcf.sys.timer         = 0u;
    mcf.sys.coastTracking = track;
    mcf.ctl.idqRef.q = 0.0f; mcf.ctl.idqRef.d = 0.0f;
    mcf.ctl.piW.integ = 0.0f;
    if (!track) { PwmMinimalImpact(); }
    mcf.sys.state = MCF_ST_STOPPING;
}

static void StoppingStep(void)
{
    const bool stopNow = MCF_TestCheckStopNowAndReset(&mcf.test);
    bool tracking = false;

    if (mcf.sys.coastTracking)
    {
        /* zero current needs the current loop on the estimator angle */
        const bool trackable = MCF_TestCurrentLoopActive(&mcf.test) &&
                               !MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_COMMUTATION);
        if (trackable) { ActiveStep(); }
        const float minOmega = mcf.mot.stopTrackMinRpm * elPerRpm;
        const float trackLimitCycles = MCF_STOP_TRACK_TIMEOUT / MCF_TS;
        const uint32_t trackLimit = (uint32_t)trackLimitCycles;
        bool trackEnd = stopNow || !trackable || (absf(mcf.est.omega) < minOmega);
        if (!trackEnd)
        {
            mcf.sys.timer++;
            trackEnd = (mcf.sys.timer >= trackLimit);
        }
        if (trackEnd)
        {
            PwmMinimalImpact();
            mcf.sys.coastTracking = false;
            mcf.sys.timer = 0u;
        }
        tracking = !stopNow;
    }
    if (!tracking)
    {
        const float coastLimitCycles = MCF_STOP_COAST_TIME / MCF_TS;
        const uint32_t coastLimit = (uint32_t)coastLimitCycles;
        bool coastEnd = stopNow;
        if (!coastEnd)
        {
            mcf.sys.timer++;
            coastEnd = (mcf.sys.timer >= coastLimit);
        }
        if (coastEnd)
        {
            mcf.sys.state = MCF_ST_STOPPED;
        }
    }
}

/* ---- normal state machine (operatingMode == NORMAL) ---- */
static void NormalFsmStep(void)
{
    switch (mcf.sys.state)
    {
    case MCF_ST_INIT:
        StateMachineInitStep();
        break;

    case MCF_ST_STOPPED:
        if (mcf.sys.runRequest)
        {
            ActiveStatesInit(true);                    /* direction is taken from the command */
            mcf.ctl.theta = MCF_ST_RAMPUP_ANGLE;
            sincosOf(mcf.ctl.theta, &mcf.ctl.sc);
            mcf.sys.state = MCF_ST_STARTING;
        }
        break;

    case MCF_ST_STARTING:
        ActiveStep();
        if (!mcf.sys.runRequest)
        {
            StopBegin(false);                          /* low speed, estimator not trusted yet */
        }
        else if (mcf.start.complete)
        {
            mcf.ctl.piW.integ = mcf.ctl.idqRef.q;       /* bumpless handover to velocity loop */
            mcf.sys.state = MCF_ST_RUNNING;
        }
        else
        {
            /* no action */
        }
        break;

    case MCF_ST_RUNNING:
        ActiveStep();
        if (!mcf.sys.runRequest)
        {
            StopBegin(true);
        }
        break;

    case MCF_ST_STOPPING:
        StoppingStep();
        break;

    case MCF_ST_FAULT:
        if (mcf.cmd.clearFault != 0u)
        {
            mcf.cmd.clearFault = 0u;
            mcf.sys.faults     = 0u;
            mcf.sys.timer      = 0u;
            mcf.sys.state      = MCF_ST_INIT;      /* re-run bootstrap + calibration */
        }
        break;

    default:                                       /* leaving a test state: full restart */
        PwmAllOff();
        mcf.sys.timer = 0u;
        mcf.sys.state = MCF_ST_INIT;
        break;
    }
}

/* ---- test state machine (operatingMode != NORMAL) ---- */
static void TestFsmStep(void)
{
    const MCF_STATE s = mcf.sys.state;

    if (s == MCF_ST_FAULT)
    {
        if (mcf.cmd.clearFault != 0u)
        {
            mcf.cmd.clearFault = 0u;
            mcf.sys.faults     = 0u;
            mcf.sys.timer      = 0u;
            mcf.sys.state      = MCF_ST_TEST_RESTART;
        }
    }
    else if ((s == MCF_ST_INIT) || (s == MCF_ST_TEST_RESTART))
    {
        StateMachineInitStep();                    /* finish bootstrap + calibration first */
    }
    else if (s == MCF_ST_STOPPING)
    {
        StoppingStep();                            /* never grab a rotor that is still coasting */
    }
    else if (mcf.test.operatingMode == (uint16_t)MCF_OM_DISABLED)
    {
        if (s != MCF_ST_TEST_DISABLE)
        {
            PwmMinimalImpact();
            mcf.sys.state = MCF_ST_TEST_DISABLE;
        }
    }
    else if (mcf.test.testRestartRequired)
    {
        mcf.sys.timer = 0u;
        mcf.sys.state = MCF_ST_TEST_RESTART;
    }
    else if (s != MCF_ST_TEST_ENABLE)
    {
        const bool wasActive = (s == MCF_ST_STARTING) || (s == MCF_ST_RUNNING);
        const bool keepStartup = MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_STARTUP_PAUSE) &&
                                 (s == MCF_ST_STARTING);
        if (!wasActive)
        {
            ActiveStatesInit(false);               /* startup stays idle: angle comes from overrides */
        }
        else if (!keepStartup)
        {
            PwmEnableMinDuty();
        }
        else
        {
            /* no action */
        }
        mcf.sys.state = MCF_ST_TEST_ENABLE;
    }
    else
    {
        ActiveStep();
    }
}

void MCF_IsrStep(void)
{
    mcf.test.timestampReference = MCF_TestProfilingCounter();

    MeasureStep();
    MCF_CaptureTimestamp(&mcf.test, MCF_TS_MEASURE_DONE);

    MCF_TestGuard(&mcf.test, &mcf.systest);
    MCF_TestPerturbationUpdate(&mcf.test);

    if (MCF_TestOperatingModeNormal(&mcf.test)) { NormalFsmStep(); }
    else                                        { TestFsmStep(); }
    MCF_CaptureTimestamp(&mcf.test, MCF_TS_STATE_MACHINE_DONE);

    MCF_TriggeredAverageStep(&mcf.test.avg, mcf.meas.idq.q);

    FaultChecks();
    mcf.sys.isrCount++;
}

void __attribute__((interrupt, auto_psv)) HAL_ADC_ISR(void);
void __attribute__((interrupt, auto_psv)) HAL_ADC_ISR(void)
{
    HAL_TestpointGp1_Activate();
    MCF_IsrStep();
    HAL_ADC_InterruptFlag_Clear();
    MCF_CaptureTimestamp(&mcf.test, MCF_TS_DIAGNOSTICS);
    MCF_TestStepIsr(&mcf.systest);
    MCAF_DiagnosticsStepIsr();            /* X2Cscope sampling */
    HAL_WATCHDOG_Timer_Clear();
    MCF_CaptureTimestamp(&mcf.test, MCF_TS_END_OF_ISR);
    HAL_TestpointGp1_Deactivate();
}

/* ------------------------------------------------------------------ */
/* 1 ms tick: buttons, potentiometer, command selection               */
/* ------------------------------------------------------------------ */
#define MCF_DEBOUNCE_MS 7u

static bool Debounce(bool raw, uint16_t *cnt, bool *state)
{
    bool event = false;
    if (raw != *state)
    {
        if (++(*cnt) >= MCF_DEBOUNCE_MS)
        {
            *state = raw;
            *cnt = 0u;
            event = raw;                     /* event on confirmed press */
        }
    }
    else
    {
        *cnt = 0u;
    }
    return event;
}

void MCF_TickStep(void)
{
#if defined(MDFU_SECURE) && MDFU_SECURE
    SECURE_GateTick();
#endif
    MotParUpdate();
    HfiParUpdate();
    QeiParUpdate();
    if (mcf.hall.state == (uint16_t)MCF_HALL_IDLE) { (void)HallRead(); }     /* Hall pin monitor for the tuner (the ISR reads it itself in the Hall mode) */
    const float spMin = mcf.mot.speedMinRpm; const float spMax = mcf.mot.speedMaxRpm;
    const bool press1 = Debounce(HAL_ButtonGp1RawInput(), &mcf.ui.db1, &mcf.ui.btn1);
    const bool press2 = Debounce(HAL_ButtonGp2RawInput(), &mcf.ui.db2, &mcf.ui.btn2);

    const float pot = (float)HAL_ADC_ValuePotentiometer() * (1.0f / MCF_ADC_COUNTS);
    mcf.meas.potNorm = pot;
    /* bidirectional: pot centre = 0 rpm, full scale = +- MCF_SPEED_MAX_RPM */
    mcf.ui.speedRpm  = (pot - 0.5f) * 2.0f * spMax;

    if (mcf.cmd.remote != 0u)
    {
        mcf.sys.runRequest = (mcf.cmd.runRemote != 0u);
        float r = mcf.cmd.speedRefRpmRemote;
        const float m = clampf(absf(r), spMin, spMax);
        if (!MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_VELOCITY_COMMAND))
        {
            mcf.ctl.speedCmdRpm = (r < 0.0f) ? -m : m;
        }
    }
    else
    {
        (void)press2;                                  /* direction comes from the pot side of centre */
        if (press1)
        {
            if (mcf.sys.state == MCF_ST_FAULT) { mcf.cmd.clearFault = 1u; }
            else                               { mcf.ui.runEnable = !mcf.ui.runEnable; }
        }
        /* The pot sets a signed speed.  Inside the dead zone (|speed| < MCF_SPEED_MIN_RPM, with hysteresis
         * while running) the motor is stopped; on the other side of centre it is stopped (coasting, never
         * braking) and restarted in the new direction. */
        const float u      = mcf.ui.speedRpm;
        const bool  active = (mcf.sys.state == MCF_ST_STARTING) || (mcf.sys.state == MCF_ST_RUNNING);
        const float thr    = active ? (0.7f * spMin) : spMin;
        bool want = mcf.ui.runEnable && (absf(u) >= thr);
        if (want && active && ((u < 0.0f) != (mcf.ctl.direction < 0)))
        {
            want = false;                              /* reversal: coast down, then restart */
        }
        mcf.sys.runRequest = want;
        if (!MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_VELOCITY_COMMAND))
        {
            const float m = clampf(absf(u), spMin, spMax);
            mcf.ctl.speedCmdRpm = (u < 0.0f) ? -m : m;
        }
    }
    if ((mcf.cmd.remote != 0u) && press1 && (mcf.sys.state == MCF_ST_FAULT))
    {
        mcf.cmd.clearFault = 1u;
    }

    /* test harness: forced run/stop (only with a valid guard key) */
    if (mcf.test.forceStateChange != (uint16_t)MCF_TEST_FORCE_STATE_INACTIVE)
    {
        if (mcf.systest.guard.key == (uint16_t)MCF_TEST_GUARD_VALID)
        {
            switch (mcf.test.forceStateChange)
            {
            case MCF_TEST_FORCE_STATE_RUN:
                mcf.sys.runRequest = true;  mcf.cmd.runRemote = 1u;
                break;
            case MCF_TEST_FORCE_STATE_STOP:
                mcf.sys.runRequest = false; mcf.cmd.runRemote = 0u;
                break;
            case MCF_TEST_FORCE_STATE_STOP_NOW:
                mcf.sys.runRequest = false; mcf.cmd.runRemote = 0u;
                mcf.test.stopNow = true;
                break;
            default:
                break;
            }
        }
        mcf.test.forceStateChange = MCF_TEST_FORCE_STATE_INACTIVE;
    }

    /* indicators */
    if (mcf.sys.state == MCF_ST_FAULT)       { HAL_LedGp2_Activate(); }
    else                                     { HAL_LedGp2_Deactivate(); }
    if ((mcf.sys.state == MCF_ST_STARTING) || (mcf.sys.state == MCF_ST_RUNNING) || (mcf.sys.state == MCF_ST_TEST_ENABLE)) { HAL_LedGp1_Activate(); }
    else                                     { HAL_LedGp1_Deactivate(); }
}

/* ------------------------------------------------------------------ */
/* Init / main loop                                                    */
/* ------------------------------------------------------------------ */
static void MotParInit(void)
{
    volatile MCF_MOT_PAR *m = &mcf.mot;
    m->magic          = MCF_MOT_PAR_MAGIC;
    m->polePairs      = MCF_POLE_PAIRS;
    m->iqMax          = MCF_IQ_MAX;
    m->speedMinRpm    = MCF_SPEED_MIN_RPM;
    m->speedMaxRpm    = MCF_SPEED_MAX_RPM;
    m->overspeedRpm   = MCF_FAULT_OVERSPEED_RPM;
    m->accelMech      = MCF_SPEED_ACCEL_MECH;
    m->decelMech      = MCF_SPEED_DECEL_MECH;
    m->stCurrent      = MCF_ST_CURRENT;
    m->stRamp         = MCF_ST_RAMP_A_PER_ISR / MCF_TS;
    m->stAccel0       = MCF_ST_ACCEL0;
    m->stAccel1       = MCF_ST_ACCEL1;
    m->stOmega0       = MCF_ST_VEL_THRESH0;
    m->stOmega1       = MCF_ST_VEL_THRESH1;
    m->stDampThresh   = MCF_ST_DAMP_THRESH;
    m->stDampGain     = MCF_ST_DAMP_GAIN;
    m->stDampIqMax    = MCF_ST_DAMP_IQMAX;
    m->stRampdownEndI = MCF_ST_RAMPDOWN_END_I;
    m->lsThreshold    = MCF_PLL_LS_THRESHOLD;
    m->baseSpeed      = MCF_PLL_BASE_SPEED;
    m->diLimit        = MCF_PLL_DI_LIMIT;
    m->stopTrackMinRpm= MCF_STOP_TRACK_MIN_RPM;
    m->cogRpmFull     = MCF_COG_RPM_FULL;
    m->cogRpmZero     = MCF_COG_RPM_ZERO;
    MotParUpdate();
}

void MCF_Init(void)
{
    MCAF_DelayMilliseconds(MCF_POWER_ON_DELAY_MS);

    (void)memset((void *)&mcf, 0, sizeof(mcf));
    MCF_TestInit(&mcf.test, &mcf.systest);
    mcf.estPar.magic = MCF_EST_PAR_MAGIC;
    mcf.estPar.rs    = MCF_RS;
    mcf.estPar.l0    = MCF_L0;
    mcf.estPar.flux  = MCF_FLUX_E;
    mcf.estPar.kEsdq = MCF_PLL_KFILT_ESDQ;
    mcf.estPar.kVel  = MCF_PLL_KFILT_VEL;
    mcf.dtc.magic = MCF_DTC_MAGIC;
    mcf.dtc.volt  = MCF_DTC_VOLT;
    mcf.dtc.knee  = MCF_DTC_KNEE;
    CogInit();
    MotParInit();
    HfiInit();
    HallInit();
    HallReset();
    QeiInit();
    QeiReset();
    QeiParUpdate();
    mcf.ui.runEnable = false;
    mcf.sys.state    = MCF_ST_INIT;
    mcf.cal.gainB = 1.0f; mcf.cal.gainA = 1.0f;
    mcf.cal.offsetB = 32768.0f; mcf.cal.offsetA = 32768.0f;
    ControlInit();

    /* peripheral set-up (equivalent of MCAF_SystemInit) */
    MCAF_PIN_MANAGER_Initialize();
    HAL_Initialize();
    HAL_PWM_SetPeriodIdentical(HAL_PARAM_PWM_PERIOD_COUNTS);
    HAL_PWM_SetDeadtimeIdentical_Motor1(HAL_PARAM_DEADTIME_COUNTS);
    HAL_PWM_SetADCTrigger();
    HAL_PWM_DutyCycle_SetIdentical(HAL_PARAM_MIN_DUTY_COUNTS);
    HAL_PWM_Outputs_Disable();
    HAL_OpAmpsEnable();
    HAL_OpAmpsInputVoltageRangeSelect();
    HAL_InterruptPrioritySet();
    HAL_ADC_SignalsInit();
    HAL_ADC_ResolutionInit();
    HAL_ADC_Enable();
    HAL_UART_ReconfigureIoMapping();
    MCAF_DiagnosticsInit();

    HAL_WATCHDOG_Timer_Enable();
    HAL_TMR_TICK_SetCallbackFunction(MCF_TickStep);

    /* start-up of the PWM / ADC trigger chain (equivalent of MCAF_SystemStart) */
    HAL_PWM_ADCTrigger1AEnable();
    HAL_PWM_SelectMasterPhase();
    HAL_PWM_ModeDoubleUpdate();
    HAL_PWM_ModuleEnable();
    HAL_ADC_InterruptFlag_Clear();
    HAL_ADC_Interrupt_Enable();
    MCF_TestProfilingStart();
    HAL_TMR_TICK_Start();
}

void MCF_MainLoop(void)
{
    MCAF_DiagnosticsStepMain();           /* X2Cscope communication */
    MCF_TestStepMain(&mcf.systest);       /* test harness: seizure / stack overflow tests */
    HAL_WATCHDOG_Timer_Clear();
    mcf.sys.mainCount++;
#if defined(MDFU_SECURE) && MDFU_SECURE
    {
        const MCF_STATE st = mcf.sys.state;
        SECURE_GateService((st == MCF_ST_INIT) || (st == MCF_ST_STOPPED) || (st == MCF_ST_FAULT)
                           || (st == MCF_ST_TEST_DISABLE), &mcf, sizeof(mcf));
    }
#endif

    if (mcf.sys.bootRequest != 0u)
    {
        const MCF_STATE s = mcf.sys.state;
        const bool idle = (s == MCF_ST_INIT) || (s == MCF_ST_STOPPED) || (s == MCF_ST_FAULT) || (s == MCF_ST_TEST_DISABLE);
        if ((mcf.sys.bootRequest == MCF_BOOT_REQUEST_KEY) && idle)
        {
            MDFU_BootEntry();             /* sets the boot entry key and resets: does not return */
        }
        mcf.sys.bootRequest = 0u;         /* wrong key or the motor is not idle: request dropped */
    }
}
