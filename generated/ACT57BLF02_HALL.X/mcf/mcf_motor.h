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
 * mcf_motor.h -- ONE sensorless FOC motor instance (floating point, SI units)
 *
 * A motor instance holds all state of one motor; its constants come from its MCF_MOTOR_CFG and every
 * peripheral access goes through its MCF_MOTOR_HW.  Up to MCF_NUM_MOTORS_MAX instances run on one core, each
 * stepped from its own ADC interrupt (MCF_MotorIsrStep) and from the common 1 ms tick (MCF_MotorTick).
 * No function here uses a configuration macro or a HAL call, so the same code serves every motor.
 */
#ifndef MCF_MOTOR_H
#define MCF_MOTOR_H

#include <stdint.h>
#include <stdbool.h>
#include "mcf_types.h"
#include "mcf_motor_cfg.h"
#include "mcf_hw.h"
#include "mcf_app_config.h"

#if MCF_HFI_BUILD
/* initial position detection + high-frequency injection of one motor (visible and tunable over X2Cscope) */
typedef struct
{
    /* ---- parameters (start values from the configuration; writable while the motor is stopped) ---- */
    uint16_t enable;          /* 1 = start with pulses + HFI (0: I-f startup)                    */
    uint16_t injMode;         /* 0 = square wave at half the PWM frequency, 1 = sine             */
    float    vh;              /* injected voltage amplitude [V]                                  */
    float    fh;              /* sine frequency [Hz]                                             */
    float    pllBw;           /* PLL natural frequency [rad/s]                                   */
    /* ---- monitor ---- */
    uint16_t state;           /* MCF_HFI_STATE                                                   */
    uint16_t error;           /* MCF_HFI_ERR_*                                                   */
    uint16_t active;          /* 1 while HFI controls the start                                  */
    uint16_t fallbacks;       /* number of starts that fell back to the I-f startup              */
    uint16_t returns;         /* number of times HFI took over again from the estimator when slowing down */
    uint16_t pulseOn;
    float    theta, omega, rpm;        /* HFI observer: angle [rad el], speed [rad/s el], speed [rpm mech] */
    float    err, errF, iqHf;          /* PLL input [rad], its magnitude filtered, q-axis HF current        */
    float    vInj, pulseVnow;          /* injected voltage / pulse voltage now [V]                          */
    float    thetaDet, aniso, anisoExp, polMetric;      /* initial position result                        */
    float    scanA[MCF_HFI_NDIR];      /* current rise along the 12 scan directions [A]                  */
    float    polA[2];                  /* summed current rise along +d / -d [A]                          */
    struct
    {
        float delta, wh, kHp, kLp, kInv, kp, ki, accelEl;
        uint16_t k, c, hoCount, fault, hold;
        uint32_t retCount;        /* ISRs the estimator speed has been below the return speed */
        int16_t  sq;
        MCF_AB   i0, i1;
        MCF_SINCOS scOld;
        float    peak, zr, zi, sumA, ph, iqLp, iqLp2, idLp, idLp2, num, den;
    } x;
} MCF_HFI_DATA;
#endif

typedef struct
{
    /* ---------------- commands (writable over X2Cscope) -------------- */
    struct
    {
        uint16_t remote;          /* 0: board user interface (pot + buttons, if this motor is selected), 1: the values below */
        uint16_t runRemote;       /* remote: 1 = run, 0 = stop                                   */
        float    speedRefRpmRemote;/* remote: mechanical speed reference [rpm], sign = direction  */
        uint16_t clearFault;      /* write 1 to acknowledge a fault                              */
    } cmd;

    /* ---------------- measurements, all SI --------------------------- */
    struct
    {
        float vdc;                /* DC bus voltage [V]                  */
        float ia, ib, ic;         /* phase currents [A]                  */
        MCF_AB iab;               /* alpha/beta currents [A]             */
        MCF_DQ idq;               /* d/q currents [A]                    */
        float iMag;               /* |idq| [A]                           */
        float pElec;              /* electrical power [W] = 1.5 (v_alpha i_alpha + v_beta i_beta), amplitude-invariant Clarke;
                                     v = voltage applied in the previous cycle, i = current measured now */
        uint16_t rawIa, rawIb, rawVdc;   /* raw ADC counts (diagnostics) */
    } meas;

    /* ---------------- ADC calibration ------------------------------- */
    struct
    {
        float offsetA, offsetB;   /* zero-current offsets [raw counts]   */
        float gainA, gainB;       /* per-core gain compensation (~1.0)   */
        float sumA, sumB, sumGA, sumGB;
        uint32_t count;
        bool  done;
    } cal;

    /* ---------------- references and controller state --------------- */
    struct
    {
        float speedCmdRpm;        /* requested mech speed, signed [rpm]  */
        float omegaCmd;           /* slew-limited speed reference [rad/s elec] */
        float omegaEst;           /* estimated speed [rad/s elec]        */
        float rpmEst;             /* estimated mech speed [rpm]          */
        float theta;              /* electrical angle used for dq [rad]  */
        MCF_SINCOS sc;
        MCF_DQ idqRef;            /* current reference [A]               */
        MCF_DQ vdq;               /* current-loop output [V]             */
        MCF_AB vab;               /* alpha/beta voltage command [V]      */
        MCF_AB vabApplied;        /* voltage applied last cycle (from duties) [V] */
        MCF_ABC vabc;
        MCF_ABC duty;             /* 0..1 */
        float vLimit;             /* dq voltage limit [V]                */
        MCF_PI piD, piQ, piW;     /* gains (kp, ki) may be changed over X2Cscope */
        uint16_t velDiv;
        int8_t   direction;
    } ctl;

    /* ---------------- PLL back-EMF estimator ------------------------ */
    struct
    {
        MCF_AB iabHist[MCF_LS_DECIM];
        uint16_t histIdx;
        MCF_AB vPrev;             /* voltage applied one cycle earlier (delay match) */
        MCF_AB es;                /* back-EMF alpha/beta [V]             */
        MCF_DQ esdq;              /* in estimated frame [V]              */
        MCF_DQ esdqF;             /* filtered [V]                        */
        float omegaMr;            /* raw speed [rad/s elec]              */
        float rho;                /* integrated angle [rad]              */
        float theta;              /* estimated angle [rad]               */
        float omega;              /* filtered speed [rad/s elec]         */
    } est;

    /* ---------------- startup ---------------------------------------- */
    struct
    {
        MCF_STARTUP_STATE state;
        float theta;              /* open-loop angle [rad]               */
        float omega;              /* open-loop speed [rad/s elec]        */
        float iNominal;           /* signed startup current [A]          */
        float torqueCmd;          /* decaying torque command [A]         */
        float thetaError;         /* open-loop minus estimated [rad]     */
        uint32_t counter;
        bool  complete;
    } start;

    /* ---------------- state machine / supervision ------------------- */
    struct
    {
        MCF_STATE state;
        uint16_t  faults;         /* MCF_FLT_* latched                   */
        uint16_t  faultsLast;
        uint32_t  timer;          /* ISR ticks                           */
        uint32_t  stallTimer;
        uint32_t  ocTimer;
        bool      runRequest;
        bool      coastTracking;  /* STOPPING with iq = id = 0 and estimator running */
        bool      regenBlock;     /* bus voltage high: braking current suppressed */
        float     vdcSupply;      /* tracked supply voltage [V]          */
        float     vdcRegenLimit;  /* braking suppressed above this [V]   */
        uint16_t  isrCount;
        uint16_t  isrTicks;       /* duration of the last ISR step [profiling counter ticks] (binding) */
        uint16_t  isrPeriodTicks; /* ISR period in the same ticks (calibrates isrTicks)               */
    } sys;

    /* ---------------- cogging compensation ---------------------------- */
    volatile MCF_COG cog;

#if MCF_HFI_BUILD
    /* ---------------- initial position detection + high-frequency injection - */
    MCF_HFI_DATA hfi;
#endif

    /* ---------------- internal ------------------------------------------ */
    struct
    {
        float cogGc[MCF_COG_NH], cogGs[MCF_COG_NH];   /* inverse current-loop gain * cos/sin(lead) per harmonic */
        float cogFade;
        float cogWslow;
        uint16_t bootPhase;
    } x;

    const MCF_MOTOR_CFG *cfg;     /* constants of this motor           */
    const MCF_MOTOR_HW  *hw;      /* peripherals of this motor         */
} MCF_MOTOR;

void MCF_MotorInit(MCF_MOTOR *m, const MCF_MOTOR_CFG *cfg, const MCF_MOTOR_HW *hw);
void MCF_MotorIsrStep(MCF_MOTOR *m);                     /* from this motor's ADC interrupt  */
void MCF_MotorTick(MCF_MOTOR *m);                        /* every 1 ms (remote commands)      */
/* local user interface for a motor that is not in remote mode: run enable + signed pot speed [rpm];
 * dead zone around 0 stops, the other side of centre coasts down and restarts in the new direction */
void MCF_MotorPotCommand(MCF_MOTOR *m, bool runEnable, float speedRpm);
bool MCF_MotorIsActive(const MCF_MOTOR *m);

#endif /* MCF_MOTOR_H */
