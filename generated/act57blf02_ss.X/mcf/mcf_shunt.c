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
 * mcf_shunt.c -- single-shunt (DC-link) current measurement, see mcf_shunt.h.  The shifting / reconstruction rules are
 * transcribed in MC_tuner/single_shunt.py (test_single_shunt.py).
 */
#include <stddef.h>
#include "mcf_motor.h"

#if MCF_SS_BUILD

#define MCF_SS_MARGIN_NS    100.0f          /* the sample ends this long before the window closes */
#define MCF_SS_ERR_TAU      0.1f            /* errRms time constant [s] */

void MCF_ShuntInit(struct MCF_MOTOR_S *m)
{
    const MCF_MOTOR_CFG *c = m->cfg;
    volatile MCF_SHUNT_DATA *s = &m->ss;
    s->minWindowNs   = c->ssMinWindowNs;
    s->sampleDelayNs = c->ssSampleDelayNs;
    s->sign          = c->ssSign;
    s->offset        = 32768.0f;
}

void MCF_ShuntMeasure(struct MCF_MOTOR_S *m)
{
    const MCF_MOTOR_CFG *c = m->cfg;
    volatile MCF_SHUNT_DATA *s = &m->ss;
    if (!((c->iSense != MCF_ISENSE_SINGLE) || (m->hw->adcIbus == NULL)))
    {
        uint16_t raw[2];
        m->hw->adcIbus(raw);
        s->raw1 = raw[0];
        s->raw2 = raw[1];
        /* the samples belong to the plan made two control steps ago */
        const MCF_SHUNT_PLAN p = s->x.running;
        s->x.running = s->x.next;
        s->x.next.active = 0u;

        /* the phase shunts (a board that has them), for the comparison only */
        const float refA = m->meas.ia; const float refB = m->meas.ib;
        if ((m->sys.state == MCF_ST_INIT) && (m->cal.count == 0u))     /* a calibration (again) starts */
        {
            s->x.sum = 0.0f;
            s->x.n = 0u;
            /* sample instants for the calibration (taken over with its first duty write): after a reset the compare
             * registers have none yet, after a run they are those of the last period */
            const uint16_t mid = (uint16_t)(0.5f * c->pwmPeriodCounts);
            const uint16_t trig[2] = { mid, mid };
            m->hw->adcIbusTrigger(trig);
        }

        if (s->reset != 0u)
        {
            s->reset = 0u;
            s->errPk = 0.0f;
            s->x.errSq = 0.0f;
            s->shifted = 0u; s->blind = 0u; s->both = 0u; s->periods = 0u;
        }

        if ((m->sys.state == MCF_ST_INIT) || (p.active == 0u))
        {
            /* inverter not switching under the control: zero current; in INIT the zero-current offset is measured, in the
             * second half of the calibration only: the first samples after a reset are not valid yet (offset up to 1 A off) */
            if ((m->sys.state == MCF_ST_INIT) && (m->cal.count >= (c->offsetCalSamples / 2u)) && (m->cal.count < c->offsetCalSamples))
            {
                s->x.sum += 0.5f * ((float)raw[0] + (float)raw[1]);
                s->x.n++;
                s->offset = s->x.sum / (float)s->x.n;
            }
            s->x.iq = 0.0f; s->x.id = 0.0f;
            s->valid = 0u;
            s->ic = 0.0f; s->ib = 0.0f; s->ia = 0.0f;
            m->meas.ic = 0.0f; m->meas.ib = 0.0f; m->meas.ia = 0.0f;
        }
        else
        {
            s->valid = p.valid;
            s->periods++;

            /* expected currents: those of the last period, turned on to the angle of this one */
            const float sn = m->ctl.sc.sin; const float cs = m->ctl.sc.cos;
            const float al = (s->x.id * cs) - (s->x.iq * sn);
            const float be = (s->x.id * sn) + (s->x.iq * cs);
            float i[3];
            i[0] = al;
            i[1] = (-0.5f * al) + (MCF_K_SQRT3_2 * be);
            i[2] = (-0.5f * al) - (MCF_K_SQRT3_2 * be);

            const float k = s->sign * c->iPerCount * m->cal.gainA;
            if ((p.valid & 2u) != 0u) { s->iMin = -k * ((float)raw[0] - s->offset); }
            if ((p.valid & 1u) != 0u) { s->iMax =  k * ((float)raw[1] - s->offset); }

            if (p.valid == 3u)
            {
                s->both++;
                i[p.phMax] = s->iMax;
                i[p.phMin] = s->iMin;
                i[3u - p.phMax - p.phMin] = -(s->iMax + s->iMin);
            }
            else if (p.valid != 0u)
            {
                /* one phase measured: the correction is shared by the other two (sum stays zero) */
                const uint16_t ph = ((p.valid & 1u) != 0u) ? p.phMax : p.phMin;
                const float meas  = ((p.valid & 1u) != 0u) ? s->iMax : s->iMin;
                const float d = meas - i[ph];
                i[0] -= 0.5f * d;
                i[1] -= 0.5f * d;
                i[2] -= 0.5f * d;
                i[ph] += 1.5f * d;
            }
            else
            {
                s->blind++;
            }

            s->ia = i[0];
            s->ib = i[1];
            s->ic = i[2];
            m->meas.ia = i[0];
            m->meas.ib = i[1];
            m->meas.ic = i[2];

            const float be1 = (i[0] + (2.0f * i[1])) * MCF_K_INV_SQRT3;
            s->x.id =  (i[0] * cs) + (be1 * sn);
            s->x.iq = (-i[0] * sn) + (be1 * cs);

            const float ea = i[0] - refA; const float eb = i[1] - refB;
            s->errA = ea;
            s->errB = eb;
            s->x.errSq += ((0.5f * ((ea * ea) + (eb * eb))) - s->x.errSq) * (c->ts / MCF_SS_ERR_TAU);
            s->errRms = __builtin_sqrtf(s->x.errSq);
            const float pk = (__builtin_fabsf(ea) > __builtin_fabsf(eb)) ? __builtin_fabsf(ea) : __builtin_fabsf(eb);
            if (pk > s->errPk) { s->errPk = pk; }
        }
    }
}

static inline int32_t Limit(int32_t x, int32_t lo, int32_t hi)
{
    return (x < lo) ? lo : ((x > hi) ? hi : x);
}

void MCF_ShuntOutput(struct MCF_MOTOR_S *m, const uint16_t counts[3])
{
    const MCF_MOTOR_CFG *c = m->cfg;
    volatile MCF_SHUNT_DATA *s = &m->ss;

    uint16_t lo = 0u; uint16_t mid = 1u; uint16_t hi = 2u; uint16_t t;
    if (counts[lo]  > counts[mid]) { t = lo;  lo  = mid; mid = t; }
    if (counts[mid] > counts[hi])  { t = mid; mid = hi;  hi  = t; }
    if (counts[lo]  > counts[mid]) { t = lo;  lo  = mid; mid = t; }

    /* timer counts per ns: the half period (pwmPeriodCounts) lasts half a control period (one PWM period per step) */
    const float perNs = 2.0e-9f * c->pwmPeriodCounts / c->ts;
    const float delayF = s->sampleDelayNs * perNs;
    const int32_t delay = (int32_t)delayF;
    const float needF = s->minWindowNs * perNs;
    int32_t need = (int32_t)needF;
    const int32_t least = delay + (int32_t)(MCF_SS_MARGIN_NS * perNs);
    if (need < least) { need = least; }

    /* range of each fall time: fall and rise = 2 x duty - fall both inside the duty limits */
    const float dMinF = c->dutyMin * c->pwmPeriodCounts;
    const int32_t dMin = (int32_t)dMinF;
    const float dMaxF = c->dutyMax * c->pwmPeriodCounts;
    const int32_t dMax = (int32_t)dMaxF;
    int32_t low[3]; int32_t up[3];
    uint16_t k;
    for (k = 0u; k < 3u; k++)
    {
        const int32_t d2 = 2 * (int32_t)counts[k];
        low[k] = ((d2 - dMax) > dMin) ? (d2 - dMax) : dMin;
        up[k]  = ((d2 - dMin) < dMax) ? (d2 - dMin) : dMax;
    }

    /* middle phase first, where both windows fit; then the outer two are moved away from it */
    const int32_t lb = (low[mid] > (low[lo] + need)) ? low[mid] : (low[lo] + need);
    const int32_t ub = (up[mid]  < (up[hi]  - need)) ? up[mid]  : (up[hi]  - need);
    int32_t e[3];
    e[mid] = (lb <= ub) ? Limit((int32_t)counts[mid], lb, ub) : Limit(lb, low[mid], up[mid]);
    const int32_t wantHi = ((int32_t)counts[hi] > (e[mid] + need)) ? (int32_t)counts[hi] : (e[mid] + need);
    const int32_t wantLo = ((int32_t)counts[lo] < (e[mid] - need)) ? (int32_t)counts[lo] : (e[mid] - need);
    e[hi] = Limit(wantHi, low[hi], up[hi]);
    e[lo] = Limit(wantLo, low[lo], up[lo]);

    uint16_t fall[3]; uint16_t rise[3]; uint16_t moved = 0u;
    for (k = 0u; k < 3u; k++)
    {
        fall[k] = (uint16_t)e[k];
        const int32_t edge = (2 * (int32_t)counts[k]) - e[k];
        rise[k] = (uint16_t)edge;
        if (fall[k] != counts[k]) { moved = 1u; }
    }

    const int32_t last = (int32_t)c->pwmPeriodCounts - 1;
    uint16_t trig[2];
    trig[0] = (uint16_t)Limit(e[lo]  + delay, 0, last);      /* -i(phase lo) */
    trig[1] = (uint16_t)Limit(e[mid] + delay, 0, last);      /* +i(phase hi) */

    m->hw->adcIbusTrigger(trig);                  /* triggers first: the duty write requests the update */
    m->hw->pwmDutyDual(rise, fall);

    uint16_t valid = 0u;
    if ((e[hi]  - e[mid]) >= need) { valid |= 1u; }
    if ((e[mid] - e[lo])  >= need) { valid |= 2u; }
    s->shifted += moved;
    s->x.next.valid  = valid;
    s->x.next.phMax  = hi;
    s->x.next.phMin  = lo;
    s->x.next.active = 1u;
}

#endif /* MCF_SS_BUILD */
