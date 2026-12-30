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
 * mcf_ai_speed.h -- neural speed controller of one motor (MCF_AI_BUILD), trained on the PC by MC_tuner/ai_speed.py:
 *
 *   iq = clamp( j * g(d, j) * outA + integ )       integ += j * ki * ts * (model - speed)   (conditional)
 *   d = [(cmd - speed) / 50, speed change / 10, command change / 10], each limited to +-3;  j = inertia / measured inertia
 *   g(d, j) = (N(d, log j) - N(-d, log j)) / 2 ;  N = 4-8-8-1 network without bias
 *   model = the speed command through a lag at the speed bandwidth; the integrator compares the measured speed with the
 *   model delayed like the speed feedback
 *
 * j comes from an estimator that uses the commanded speed ramps.  mcf_motor.c keeps the speed PI: it is used when
 * enable = 0 and, latched until the motor stops, when the supervision sees the network misbehave.
 */
#ifndef MCF_AI_SPEED_H
#define MCF_AI_SPEED_H

#include <stdint.h>

#define MCF_AI_HIDDEN     8u
#define MCF_AI_WEIGHTS_N  (4u * MCF_AI_HIDDEN + MCF_AI_HIDDEN * MCF_AI_HIDDEN + MCF_AI_HIDDEN)

/* visible over X2Cscope; enable and trim are writable while running */
typedef struct
{
    uint16_t enable;          /* 1: the network controls the speed, 0: the speed PI                       */
    uint16_t trim;            /* 1: the last layer adjusts on line (bounded)                              */
    uint16_t fallback;        /* 1: supervision switched to the PI, until the motor stops                 */
    uint16_t fallbacks;       /* number of these since power-up                                           */
    float    j;               /* estimated inertia / measured inertia                                     */
    float    model;           /* wanted speed response [rad/s el]                                         */
    float    modelSeen;       /* ... as the speed feedback would report it (its lag)                      */
    float    integ;           /* integrator [A]                                                           */
    float    net;             /* network part of iq [A]                                                   */
    float    w3[MCF_AI_HIDDEN];   /* last layer in use (starts at the trained values)                     */
    struct
    {
        uint16_t active;      /* the states below belong to the running control */
        uint16_t flips; uint16_t window;
        uint16_t errCount;
        uint16_t wasPi;       /* the last step was the PI: take over without a step */
        int16_t  duSign;
        float    piInteg;     /* what was last written into the PI: another value = the control was reset */
        float    y; float r; float iq;    /* last step */
        float    yEst; float rEst; float uEst; float iLag;
        float    lp[3]; float hp[3];
        float    szi; float sza; float aHat;
        float    w3Span;
    } x;
} MCF_AI_DATA;

struct MCF_MOTOR_S;
void MCF_AiInit(struct MCF_MOTOR_S *m);
/* one speed-loop period: returns the q current; ref = slewed speed command, meas = speed feedback [rad/s el] */
float MCF_AiSpeedStep(struct MCF_MOTOR_S *m, float ref, float meas, float outMin, float outMax);
/* motor stops: a fallback is forgotten */
void MCF_AiStop(struct MCF_MOTOR_S *m);

#endif /* MCF_AI_SPEED_H */
