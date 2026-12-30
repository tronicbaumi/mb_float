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
 * mcf_shunt.h -- single-shunt (DC-link) current measurement of one motor (MCF_SS_BUILD, MCF_SHUNT_MODE 2)
 *
 * The phase currents are rebuilt from the DC-link current alone and used for the control.  The PWM runs in dual-edge
 * centre-aligned mode: every phase has its own on-time before the centre of the period (rise) and after it (fall).  The
 * DC link is sampled twice in the SECOND half (the half before the control interrupt), where a phase is high while the
 * half-period counter is below its fall time.  With the sorted fall times lo < mid < hi:
 *     lo  ... mid : IBUS = -i(phase with lo)
 *     mid ... hi  : IBUS = +i(phase with hi)
 * and ia + ib + ic = 0 gives the third phase.  Where two on-times are closer than the shortest usable window, the fall
 * times are moved apart and the rise times the opposite way (rise + fall = 2 x duty): the average voltage is unchanged.
 * A window that can not be opened (near the duty limits) is bridged with the dq current of the last period.
 */
#ifndef MCF_SHUNT_H
#define MCF_SHUNT_H

#include <stdint.h>

typedef struct
{
    uint16_t active;          /* a sample plan exists (the control drives the inverter)  */
    uint16_t valid;           /* bit 0: +i window usable, bit 1: -i window usable        */
    uint16_t phMax; uint16_t phMin;
} MCF_SHUNT_PLAN;

/* visible over X2Cscope; minWindowNs, sampleDelayNs, sign are writable while stopped or running */
typedef struct
{
    float    minWindowNs;     /* shortest usable window                                                  */
    float    sampleDelayNs;   /* sample instant after the edge that opens the window                     */
    float    sign;            /* polarity of the IBUS sensing (+1 / -1)                                  */
    float    ia; float ib; float ic;      /* rebuilt phase currents [A]: the currents the control uses               */
    float    iMax; float iMin;      /* the two samples as phase currents [A]                                   */
    float    errA; float errB;      /* diagnostic only: rebuilt - phase shunt, on a board that has them [A]    */
    float    errRms;          /* RMS of errA / errB (time constant 0.1 s) [A]                            */
    float    errPk;           /* largest |err| since the last reset                                      */
    uint16_t reset;           /* write 1: errPk, errRms and the counters restart                         */
    uint16_t valid;           /* windows of the last samples (bits as MCF_SHUNT_PLAN.valid)              */
    uint16_t raw1; uint16_t raw2;      /* IBUS counts (left aligned): -i, +i sample                               */
    float    offset;          /* IBUS count at zero current                                              */
    uint32_t periods;         /* periods with samples                                                    */
    uint32_t both;            /* ... of them with both windows usable                                    */
    uint32_t blind;           /* ... of them with no usable window                                       */
    uint32_t shifted;         /* periods with shifted edges                                              */
    struct
    {
        float          errSq;
        float          sum;
        uint32_t       n;
        float          id; float iq;          /* last currents, turning frame (bridges a missing window)  */
        MCF_SHUNT_PLAN next; MCF_SHUNT_PLAN running;   /* new values act from the next PWM period: two steps ahead */
    } x;
} MCF_SHUNT_DATA;

struct MCF_MOTOR_S;
void MCF_ShuntInit(struct MCF_MOTOR_S *m);
/* start of the control step, after the phase channels: meas.ia / ib / ic from the DC-link samples of the period before */
void MCF_ShuntMeasure(struct MCF_MOTOR_S *m);
/* instead of pwmDuty: shifts the edges, places the two sample triggers and writes the PWM (counts = duty x half period) */
void MCF_ShuntOutput(struct MCF_MOTOR_S *m, const uint16_t counts[3]);

#endif /* MCF_SHUNT_H */
