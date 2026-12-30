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
 * mcf_ai_speed.c -- see mcf_ai_speed.h.  The arithmetic is that of MC_tuner/ai_speed.py (AiController, Estimator),
 * with which the weights were trained and checked (test_ai_speed.py): change both together.
 */
#include <math.h>
#include "mcf_motor.h"

#if MCF_AI_BUILD

#define AI_H              MCF_AI_HIDDEN
#define AI_E_SCALE        50.0f
#define AI_D_SCALE        10.0f
#define AI_CLIP           3.0f
#define AI_J_MIN          0.2f
#define AI_J_MAX          6.0f
#define AI_TRIM_GAIN      4.0e-3f
#define AI_TRIM_LEAK      5.0e-4f
#define AI_TRIM_LIMIT     0.3f
/* supervision */
#define AI_ERR_ABS        100.0f        /* rad/s el: the speed is off the wanted response by more than this ...   */
#define AI_ERR_REL        0.25f         /* ... and this share of it ...                                           */
#define AI_ERR_STEPS      200u          /* ... for this many speed-loop periods (not: at the current limit and
                                         * pushing the right way)                                                  */
#define AI_FLIP_LEVEL     0.15f         /* iq changes larger than this share of iqMax ...                         */
#define AI_FLIP_WINDOW    100u          /* ... that reverse more often than AI_FLIP_MAX within this window        */
#define AI_FLIP_MAX       20u

static inline float Limit(float x, float lo, float hi)
{
    return (x < lo) ? lo : ((x > hi) ? hi : x);
}

/* tanh as trained: x (27 + x^2) / (27 + 9 x^2), limited to +-3 */
static inline float Act(float x)
{
    const float c = Limit(x, -3.0f, 3.0f);
    const float s = c * c;
    return c * (27.0f + s) / (27.0f + (9.0f * s));
}

/* N(x); h2 receives the outputs of the second layer (the inputs of the last one) */
static float Forward(const float *w, const float *w3, const float x[4], float h2[AI_H])
{
    float h1[AI_H];
    uint16_t i; uint16_t k;
    for (i = 0u; i < AI_H; i++, w += 4)
    {
        h1[i] = Act((w[0] * x[0]) + (w[1] * x[1]) + (w[2] * x[2]) + (w[3] * x[3]));
    }
    float y = 0.0f;
    for (i = 0u; i < AI_H; i++, w += AI_H)
    {
        float z = 0.0f;
        for (k = 0u; k < AI_H; k++) { z += w[k] * h1[k]; }
        h2[i] = Act(z);
        y += w3[i] * h2[i];
    }
    return y;
}

void MCF_AiInit(struct MCF_MOTOR_S *m)
{
    const MCF_MOTOR_CFG *c = m->cfg;
    MCF_AI_DATA *a = &m->ai;
    a->enable = c->aiEnable;
    a->trim   = c->aiTrim;
    a->j      = 1.0f;
    a->x.aHat = c->aiA;
    float big = 0.1f;
    uint16_t i;
    for (i = 0u; i < AI_H; i++)
    {
        a->w3[i] = c->aiW[MCF_AI_WEIGHTS_N - AI_H + i];
        if (fabsf(a->w3[i]) > big) { big = fabsf(a->w3[i]); }
    }
    a->x.w3Span = AI_TRIM_LIMIT * big;
}

void MCF_AiStop(struct MCF_MOTOR_S *m)
{
    m->ai.fallback = 0u;
    m->ai.x.active = 0u;
}

/* band pass of the estimator: a constant load drops out */
static inline float Band(MCF_AI_DATA *a, uint16_t n, float v)
{
    a->x.lp[n] += 0.08f * (v - a->x.lp[n]);
    a->x.hp[n] += 0.02f * (a->x.lp[n] - a->x.hp[n]);
    return a->x.lp[n] - a->x.hp[n];
}

/* inertia: a = E[z acc] / E[z iq] with z = the change of the COMMAND (not correlated with the speed noise) */
static void Estimate(const MCF_MOTOR_CFG *c, MCF_AI_DATA *a, float ref, float meas, float iq)
{
    const float acc = (meas - a->x.yEst) / c->velTs;
    const float dr  = (ref  - a->x.rEst) / c->velTs;
    a->x.yEst = meas;
    a->x.rEst = ref;
    a->x.iLag += c->aiKlag * (a->x.uEst - a->x.iLag);      /* the iq of the last step acts on this speed */
    a->x.uEst = iq;
    const float ab = Band(a, 0u, acc); const float ib = Band(a, 1u, a->x.iLag); const float zb = Band(a, 2u, dr);
    const float accel = c->accelLimEl / c->velTs;
    if (fabsf(zb) > (0.02f * accel))
    {
        a->x.szi = (0.998f * a->x.szi) + (zb * ib);
        a->x.sza = (0.998f * a->x.sza) + (zb * ab);
        if (a->x.szi > (0.008f * accel * c->iqMax))
        {
            const float v = Limit(a->x.sza / a->x.szi, c->aiA / AI_J_MAX, c->aiA / AI_J_MIN);
            a->x.aHat += 0.03f * (v - a->x.aHat);
        }
    }
    a->j = c->aiA / a->x.aHat;
}

/* the network part of iq [A]; phi receives d g / d w3 */
static float NetPart(const MCF_MOTOR_CFG *c, MCF_AI_DATA *a, const float d[3], float phi[AI_H])
{
    float x[4] = { d[0], d[1], d[2], logf(a->j) };
    float hp[AI_H]; float hn[AI_H];
    const float yp = Forward(c->aiW, a->w3, x, hp);
    x[0] = -x[0];  x[1] = -x[1];  x[2] = -x[2];
    const float yn = Forward(c->aiW, a->w3, x, hn);
    uint16_t i;
    for (i = 0u; i < AI_H; i++) { phi[i] = 0.5f * (hp[i] - hn[i]); }
    return a->j * c->aiOutA * 0.5f * (yp - yn);
}

static void Supervise(const MCF_MOTOR_CFG *c, MCF_AI_DATA *a, float meas, float iq, int limited)
{
    float band = AI_ERR_REL * fabsf(a->modelSeen);
    if (band < AI_ERR_ABS) { band = AI_ERR_ABS; }
    const float err = a->modelSeen - meas;
    const int excused = (limited != 0) && ((iq * err) >= 0.0f);
    if ((excused == 0) && (fabsf(err) > band)) { a->x.errCount++; }
    else { a->x.errCount = 0u; }

    const float du = iq - a->x.iq;
    if (fabsf(du) > (AI_FLIP_LEVEL * c->iqMax))
    {
        const int16_t s = (du > 0.0f) ? 1 : -1;
        if (s != a->x.duSign) { a->x.flips++; }
        a->x.duSign = s;
    }
    if (++a->x.window >= AI_FLIP_WINDOW)
    {
        a->x.window = 0u;
        a->x.flips  = 0u;
    }
    if ((a->x.errCount >= AI_ERR_STEPS) || (a->x.flips > AI_FLIP_MAX) || !isfinite(iq))
    {
        a->fallback = 1u;
        a->fallbacks++;
    }
}

float MCF_AiSpeedStep(struct MCF_MOTOR_S *m, float ref, float meas, float outMin, float outMax)
{
    const MCF_MOTOR_CFG *c = m->cfg;
    MCF_AI_DATA *a = &m->ai;
    MCF_PI *pi = &m->ctl.piW;
    float phi[AI_H];

    /* first step, or the control was reset / preloaded (start handover): take over its integrator */
    if ((a->x.active == 0u) || (pi->integ != a->x.piInteg))
    {
        a->x.active = 1u;
        a->integ  = Limit(pi->integ, outMin, outMax);
        a->x.yEst = meas; a->x.y    = a->x.yEst;
        a->x.rEst = ref; a->x.r    = a->x.rEst;
        a->x.iq   = a->x.uEst = a->x.iLag = a->integ;
        a->model  = meas;
        a->modelSeen = meas;
        a->x.errCount = 0u; a->x.window = 0u; a->x.flips = 0u;
        a->x.wasPi = 0u;
        uint16_t n;
        for (n = 0u; n < 3u; n++) { a->x.hp[n] = 0.0f; a->x.lp[n] = 0.0f; }
    }

    float d[3];
    d[0] = Limit((ref - meas) / AI_E_SCALE, -AI_CLIP, AI_CLIP);
    d[1] = Limit((meas - a->x.y) / AI_D_SCALE, -AI_CLIP, AI_CLIP);
    d[2] = Limit((ref - a->x.r) / AI_D_SCALE, -AI_CLIP, AI_CLIP);

    a->modelSeen += c->aiKlag * (a->model - a->modelSeen);

    float iq;
    if ((a->enable != 0u) && (a->fallback == 0u))
    {
        a->net = NetPart(c, a, d, phi);
        if (a->x.wasPi != 0u) { a->integ = Limit(a->x.iq - a->net, outMin, outMax); }
        const float e = a->modelSeen - meas;
        float integ = a->integ + (a->j * c->aiKi * c->velTs * e);
        const float raw = a->net + integ;
        iq = Limit(raw, outMin, outMax);
        if (((raw > outMax) && (e > 0.0f)) || ((raw < outMin) && (e < 0.0f))) { integ = a->integ; }
        a->integ = Limit(integ, outMin, outMax);
        if ((a->trim != 0u) && (raw > outMin) && (raw < outMax)
            && ((fabsf(ref - a->x.r) + fabsf(a->model - ref)) > 0.5f))
        {
            /* more current gives more speed: (model - speed) is the direction of the correction */
            const float em = Limit((a->model - meas) / AI_E_SCALE, -1.0f, 1.0f);
            uint16_t i;
            for (i = 0u; i < AI_H; i++)
            {
                const float w0 = c->aiW[MCF_AI_WEIGHTS_N - AI_H + i];
                const float w  = a->w3[i] + (AI_TRIM_GAIN * em * phi[i]) - (AI_TRIM_LEAK * (a->w3[i] - w0));
                a->w3[i] = Limit(w, w0 - a->x.w3Span, w0 + a->x.w3Span);
            }
        }
        Supervise(c, a, meas, iq, (raw <= outMin) || (raw >= outMax));
        /* the PI follows, so that a switch to it is without a step */
        pi->integ = Limit(iq - (pi->kp * (ref - meas)), outMin, outMax);
        pi->out   = iq;
        a->x.wasPi = 0u;
    }
    else
    {
        iq = MCF_PiStep(pi, ref, meas, c->velTs);
        a->net = 0.0f;
        a->x.wasPi = 1u;
    }

    a->model += c->aiKmodel * (ref - a->model);
    a->x.y = meas;
    a->x.r = ref;
    a->x.iq = iq;
    a->x.piInteg = pi->integ;
    Estimate(c, a, ref, meas, iq);
    return iq;
}

#endif /* MCF_AI_BUILD */
