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
 * mcf.h -- floating-point FOC application (all values in SI units)
 *
 * The single global object `mcf` holds all state and is what X2Cscope looks at.
 */
#ifndef MCF_H
#define MCF_H

#include <stdint.h>
#include <stdbool.h>
#include "mcf_config.h"
#include "mcf_test.h"

typedef struct { float a; float b; float c; }        MCF_ABC;
typedef struct { float alpha; float beta; }    MCF_AB;
typedef struct { float d; float q; }           MCF_DQ;
typedef struct { float sin; float cos; }       MCF_SINCOS;

typedef struct
{
    float kp;        /* proportional gain               */
    float ki;        /* integral gain  [out/in/s]       */
    float integ;     /* integrator state (output units) */
    float outMin;
    float outMax;
    float out;       /* last output                     */
} MCF_PI;

/* write MCF_BOOT_REQUEST_KEY to mcf.sys.bootRequest (X2Cscope): when the motor is idle the device resets into the
   boot loader (bootloader.X), which then waits for a new application image (MDFU protocol over the X2Cscope UART) */
#define MCF_BOOT_REQUEST_KEY  0xB007u

typedef enum
{
    MCF_ST_INIT = 0,      /* power-up, offset calibration                */
    MCF_ST_STOPPED,       /* idle, bootstrap capacitors kept charged     */
    MCF_ST_STARTING,      /* open-loop I-f startup                       */
    MCF_ST_RUNNING,       /* sensorless closed loop                      */
    MCF_ST_STOPPING,      /* coasting down                               */
    MCF_ST_FAULT,
    /* test-harness state machine (operatingMode != NORMAL) */
    MCF_ST_TEST_DISABLE,  /* outputs idle (minimal impact)               */
    MCF_ST_TEST_RESTART,  /* bootstrap + offset calibration              */
    MCF_ST_TEST_ENABLE    /* active control as selected by operatingMode */
} MCF_STATE;

typedef enum
{
    MCF_SU_BOOTSTRAP = 0, /* charge bootstrap caps                       */
    MCF_SU_RAMPUP,        /* ramp current at rampup angle                */
    MCF_SU_ALIGN,         /* step angle                                  */
    MCF_SU_ACCEL0,        /* open-loop acceleration, stage 0             */
    MCF_SU_ACCEL1,        /* open-loop acceleration, stage 1             */
    MCF_SU_HOLD,
    MCF_SU_RAMPDOWN,      /* torque command decays, estimator takes over */
    MCF_SU_TRANSITION,    /* angle error converges to zero               */
    MCF_SU_COMPLETE
} MCF_STARTUP_STATE;

enum
{
    MCF_FLT_OVERCURRENT = 0x0001,
    MCF_FLT_OVERVOLTAGE = 0x0002,
    MCF_FLT_UNDERVOLTAGE= 0x0004,
    MCF_FLT_HW_FAULT    = 0x0008,   /* comparator / PWM fault input */
    MCF_FLT_CAL         = 0x0010,   /* current offset calibration out of range */
    MCF_FLT_STALL       = 0x0020,
    MCF_FLT_OVERSPEED   = 0x0040
};

#define MCF_EST_PAR_MAGIC 0xE57Au

/* Sensorless estimator parameters, adjustable at run time over X2Cscope (see MC_tuner).
 * Initialised from mcf_config.h; located at the end of MCF_DATA so that the addresses of all
 * other members do not change when this struct is added. */
typedef struct
{
    uint16_t magic;          /* MCF_EST_PAR_MAGIC when the firmware has this struct */
    float rs;                /* stator resistance [ohm]                */
    float l0;                /* mean inductance (Ld+Lq)/2 [H]          */
    float flux;              /* back-EMF constant (flux linkage) [V*s/rad electrical] */
    float kEsdq;             /* e_dq low-pass pole [rad/s]             */
    float kVel;              /* speed low-pass pole [rad/s]            */
} MCF_EST_PAR;

#define MCF_COG_MAGIC 0xC06Au
#define MCF_COG_NH    12

/* Cogging / periodic torque ripple compensation (see mcf_config.h).  The floats are laid out as
 * a1,b1,a2,b2,... and rc1,rs1,rc2,rs2,... so that the code can walk through them as arrays while X2Cscope sees plain names. */
typedef struct
{
    uint16_t magic;          /* MCF_COG_MAGIC when the firmware has this struct               */
    uint16_t acc;            /* 1 = accumulate the speed-ripple demodulation (identification) */
    float gain;              /* compensation gain 0 ... 1                                      */
    float minRpm;            /* compensation / accumulation only above this speed [rpm mech]   */
    float accN;              /* samples accumulated                                            */
    float ff;                /* feedforward torque current applied now [A]                     */
    float a1; float b1; float a2; float b2; float a3; float b3; float a4; float b4; float a5; float b5; float a6; float b6; float a7; float b7; float a8; float b8; float a9; float b9; float a10; float b10; float a11; float b11; float a12; float b12;   /* table [A]            */
    float rc1; float rs1; float rc2; float rs2; float rc3; float rs3; float rc4; float rs4; float rc5; float rs5; float rc6; float rs6; float rc7; float rs7; float rc8; float rs8; float rc9; float rs9; float rc10; float rs10; float rc11; float rs11; float rc12; float rs12;   /* sum(speed ripple * cos / sin(h*theta)) [rad/s] */
} MCF_COG;

#define MCF_MOT_PAR_MAGIC 0x307Au

/* Motor-dependent run-time parameters (pole pairs, speed range, I-f startup, estimator thresholds).
 * Initialised from mcf_config.h; the MC tuner writes them for the motor under test so that one firmware
 * can measure and run motors with very different parameters without a rebuild.  Electrical speeds are
 * [rad/s el], mechanical speeds [rpm]. */
typedef struct
{
    uint16_t magic;          /* MCF_MOT_PAR_MAGIC when the firmware has this struct     */
    float polePairs;         /* rpm <-> rad/s el conversion                             */
    float iqMax;             /* speed-PI output limit [A]                               */
    float speedMinRpm;       /* smallest speed command [rpm mech]                       */
    float speedMaxRpm;       /* largest speed command [rpm mech]                        */
    float overspeedRpm;      /* overspeed fault [rpm mech]                              */
    float accelMech;         /* speed reference slew, accelerating [rad/s^2 mech]       */
    float decelMech;         /* speed reference slew, decelerating [rad/s^2 mech]       */
    float stCurrent;         /* I-f startup current amplitude [A]                       */
    float stRamp;            /* startup current ramp [A/s]                              */
    float stAccel0;          /* I-f acceleration, stage 0 [rad/s^2 el]                  */
    float stAccel1;          /* I-f acceleration, stage 1 [rad/s^2 el]                  */
    float stOmega0;          /* end of stage 0 [rad/s el]                               */
    float stOmega1;          /* end of stage 1 = handover to the estimator [rad/s el]   */
    float stDampThresh;      /* startup damping active above this speed [rad/s el]      */
    float stDampGain;        /* startup damping gain [A per rad/s el]                   */
    float stDampIqMax;       /* startup damping current limit [A]                       */
    float stRampdownEndI;    /* handover finished below this torque current [A]         */
    float lsThreshold;       /* estimator: di/dt over 8 samples below this speed [rad/s el] */
    float baseSpeed;         /* estimator: sign selection speed [rad/s el]              */
    float diLimit;           /* estimator: di/dt clamp [A/s]                            */
    float stopTrackMinRpm;   /* stop: inverter released below this speed [rpm mech]     */
    float cogRpmFull;        /* cogging compensation: full up to this speed [rpm mech]  */
    float cogRpmZero;        /* cogging compensation: off above this speed [rpm mech]   */
} MCF_MOT_PAR;

#define MCF_HFI_MAGIC 0x4F1Cu
#define MCF_HFI_NDIR  12          /* pulse directions of the initial position scan (30 deg apart) */

enum
{
    MCF_HFI_IDLE = 0,       /* run = 0: zero current, no injection                                       */
    MCF_HFI_SCAN,           /* initial position: voltage pulses in MCF_HFI_NDIR directions -> d axis mod 180 deg */
    MCF_HFI_POLARITY,       /* initial position: two longer pulses along +d / -d -> magnet polarity      */
    MCF_HFI_RUN,            /* HF injection in the estimated d axis, PLL on the q-axis HF current        */
    MCF_HFI_FAIL            /* see mcf.hfi.error; run = 0 clears it                                      */
};    /* MCF_HFI_STATE */

enum
{
    MCF_HFI_ERR_NONE = 0,
    MCF_HFI_ERR_PULSE_CURRENT,   /* pulse current above pulseIMax (reduce pulseV / pulseCycles)            */
    MCF_HFI_ERR_NO_SALIENCY,     /* the scan shows less anisotropy than Ld / Lq predict                    */
    MCF_HFI_ERR_POLARITY,        /* +d / -d pulses give (almost) the same current: larger polV / polCycles, or set thetaInit */
    MCF_HFI_ERR_SPEED,           /* |speed| above maxRpm (HFI is a standstill / low-speed method)          */
    MCF_HFI_ERR_PARAM            /* Ld / Lq / vh not usable                                                */
};

/* High-frequency injection (HFI) test: mcf.test.operatingMode = MCF_OM_HFI (4, guard key required).
 *
 * A high-frequency voltage is added to the d axis of the ESTIMATED frame: either a square wave of half the PWM
 * frequency (+vh, -vh, +vh ... in successive control cycles = 10 kHz) or a sine wave of adjustable frequency fh.
 * With the angle error  e = theta_rotor - theta_est  the HF current in the estimated q axis is proportional to
 *     (1/Ld - 1/Lq)/2 * sin(2 e) * vh;
 * it is demodulated (square wave: second difference of the current times the sign of the injection; sine: high-pass,
 * multiplication with the carrier, low-pass), normalised with Ld, Lq and vh, and drives a type-2 PLL that delivers
 * theta_est and omega_est.  Both replace the back-EMF estimator, so the method works at standstill and at low speed.
 * run = 1 first measures the start angle with a few voltage pulses (initDetect = 1), then closes the loop.
 * All fields are SI units; commands and parameters may be changed at run time over X2Cscope. */
typedef struct
{
    uint16_t magic;          /* MCF_HFI_MAGIC when the firmware has this struct                        */

    /* ---------------- commands ------------------------------------ */
    uint16_t run;            /* 1 = start (pulses, then HFI loop), 0 = stop / clear a failure           */
    uint16_t initDetect;     /* 1 = initial position by pulses, 0 = start at thetaInit                  */
    uint16_t injMode;        /* 0 = square wave at half the PWM frequency, 1 = sine wave of fh          */
    uint16_t speedLoop;      /* 1 = speed loop on the HFI speed (speedCmdRpm), 0 = torque current iqCmd  */
    uint16_t polInvert;      /* 1 = swap the polarity decision of the pulses                            */
    float iqCmd;             /* torque current command [A] (speedLoop = 0)                              */
    float idCmd;             /* d current command [A] (speedLoop = 0)                                   */
    float speedCmdRpm;       /* mechanical speed command [rpm] (speedLoop = 1)                          */
    float iSlew;             /* current command slew [A/s]                                              */
    float thetaInit;         /* start angle for initDetect = 0 [rad el]                                 */

    /* ---------------- injection and observer ------------------------ */
    float vh;                /* injection amplitude [V]                                                 */
    float fh;                /* sine frequency [Hz] (injMode = 1)                                       */
    float ld; float lq;            /* motor inductances [H] (set by the tuner)                                */
    float pllBw;             /* PLL natural frequency [rad/s]                                           */
    float pllZeta;           /* PLL damping                                                             */
    float csComp;            /* cross-saturation compensation: angle offset per q current [rad/A]       */
    float maxRpm;            /* speed limit [rpm mech]: torque is tapered to zero towards it, fail above 1.5 x  */

    /* ---------------- initial position pulses ----------------------- */
    uint16_t pulseCycles;    /* scan pulse: +v for n cycles, then -v for n cycles [50 us each]          */
    uint16_t polCycles;      /* polarity pulse length                                                   */
    uint16_t settleCycles;   /* zero voltage after each pulse pair                                      */
    float pulseV;            /* scan pulse voltage [V]                                                  */
    float polV;              /* polarity pulse voltage [V]                                              */
    float pulseIMax;         /* abort the pulses above this current [A]                                 */
    float polMin;            /* smallest accepted polarity contrast (A0-A1)/(A0+A1)                     */

    /* ---------------- results / monitor ----------------------------- */
    uint16_t state;          /* MCF_HFI_STATE                                                           */
    uint16_t error;          /* MCF_HFI_ERR_*                                                           */
    float theta;             /* observer angle = angle used for the dq transforms [rad el]              */
    float omega;             /* observer speed [rad/s el]                                               */
    float rpm;               /* observer speed [rpm mech]                                               */
    float err;               /* angle error estimate = 0.5 * normalised demodulated current [rad]       */
    float errF;              /* |err| low-pass filtered [rad]                                           */
    float iqHf;              /* demodulated HF q current (signed, before normalisation) [A]             */
    float vInj;              /* injected voltage, d axis of the estimated frame [V]                     */
    float thetaDet;          /* angle found by the pulses [rad el]                                      */
    float aniso;             /* measured anisotropy (a2/a0 of the pulse currents)                       */
    float anisoExp;          /* anisotropy expected from Ld, Lq = |Lq-Ld|/(Lq+Ld)                       */
    float polMetric;         /* polarity contrast (A0-A1)/(A0+A1)                                       */
    float scanA0; float scanA1; float scanA2; float scanA3; float scanA4; float scanA5; float scanA6; float scanA7; float scanA8; float scanA9; float scanA10; float scanA11;   /* scan: current rise along pulse direction k (phi = -180 deg + k * 30 deg) [A] */
    float polA0; float polA1;      /* polarity: current rise along +d and -d [A]                              */

    /* ---------------- internal (visible for debugging) ---------------- */
    uint16_t pulseOn;        /* 1 = current loop bypassed, pulseVnow is applied along theta             */
    float pulseVnow;         /* [V]                                                                     */
} MCF_HFI;

#define MCF_DTC_MAGIC 0xD7C1u

/* Dead-time compensation (see mcf_config.h): the phase voltage command gets  + volt * clip(i_phase / knee, -1, 1).
 * volt = 0 switches it off.  Adjustable at run time over X2Cscope (the tuner's dead_v / dead_knee). */
typedef struct
{
    uint16_t magic;          /* MCF_DTC_MAGIC when the firmware has this struct                */
    float volt;              /* dead-time voltage drop per phase [V], 0 = off                  */
    float knee;              /* phase current over which the drop saturates [A]                */
    float va; float vb; float vc;        /* compensation added to the phase voltages now [V]               */
} MCF_DTC;

#define MCF_HALL_MAGIC 0x4A11u

enum
{
    MCF_HALL_IDLE = 0,      /* run = 0: zero current                                                      */
    MCF_HALL_ALIGN,         /* calibration: d current holds the rotor at electrical angle 0               */
    MCF_HALL_CAL_FWD,       /* calibration: field turns forward, Hall edge angles are recorded            */
    MCF_HALL_CAL_BWD,       /* calibration: field turns backward, edges are averaged (cancels the lag)    */
    MCF_HALL_RUN,           /* current loop (or speed loop) on the Hall angle                             */
    MCF_HALL_FAIL           /* see mcf.hall.error; run = 0 clears it                                      */
};    /* MCF_HALL_STATE */

enum
{
    MCF_HALL_ERR_NONE = 0,
    MCF_HALL_ERR_INVALID,        /* Hall code 000 or 111: sensor supply / wiring / pin selection (pinA..pinC)  */
    MCF_HALL_ERR_CAL,            /* calibration did not see six distinct sectors (rotor did not follow)        */
    MCF_HALL_ERR_SEQUENCE,       /* a sector was skipped while running (glitch or lost rotor)                  */
    MCF_HALL_ERR_SPEED,          /* |speed| above 1.5 x maxRpm                                                 */
    MCF_HALL_ERR_NO_TABLE        /* calibrate = 0 but no valid edge table (seq0..5 / edge0..5)                 */
};    /* MCF_HALL_ERR */

/* Hall-sensor rotor position: mcf.test.operatingMode = MCF_OM_HALL (5, guard key required).
 * The three Hall lines are read from PORT C (default A = RC6, B = RC7, C = RC8: the QEI pins, same connector lines as
 * M1_HALL_A/B/C).  run = 1 first calibrates the six sector boundaries: the rotor is aligned with a d current, then the
 * current field is turned forward and backward and the electrical angle of every Hall transition is recorded (the mean of
 * both directions cancels the rotor lag).  After that the angle is the sector boundary at each transition, interpolated
 * with the speed measured between transitions, and the sector centre at standstill.  The edge table can also be written
 * by hand (calibrate = 0), e.g. to repeat a run without the calibration sweep. */
typedef struct
{
    uint16_t magic;          /* MCF_HALL_MAGIC when the firmware has this struct                       */

    /* ---------------- commands ------------------------------------ */
    uint16_t run;            /* 1 = start (calibration, then Hall loop), 0 = stop / clear a failure     */
    uint16_t calibrate;      /* 1 = calibrate at every start, 0 = use seq0..5 / edge0..5                */
    uint16_t speedLoop;      /* 1 = speed loop (speedCmdRpm), 0 = torque current iqCmd                  */
    uint16_t pinA; uint16_t pinB; uint16_t pinC;   /* PORT C bit of Hall A, B, C                                          */
    uint16_t invert;         /* XOR mask on the 3-bit Hall code                                         */
    float iqCmd;             /* torque current command [A] (speedLoop = 0)                              */
    float idCmd;             /* d current command [A] (speedLoop = 0)                                   */
    float speedCmdRpm;       /* mechanical speed command [rpm] (speedLoop = 1)                          */
    float iSlew;             /* current command slew [A/s]                                              */
    float maxRpm;            /* speed limit [rpm mech]: torque is tapered to zero towards it            */
    float calCurrent;        /* d current during the calibration [A]                                    */
    float calRate;           /* calibration field speed [rad/s electrical]                              */
    float offset;            /* added to the Hall angle [rad el] (manual fine adjustment)               */
    uint16_t interp;         /* 1 = interpolate between transitions with the measured speed             */

    /* ---------------- results / monitor ----------------------------- */
    uint16_t state;          /* MCF_HALL_STATE                                                          */
    uint16_t error;          /* MCF_HALL_ERR_*                                                          */
    uint16_t raw;            /* Hall code A | B << 1 | C << 2 after invert                              */
    uint16_t portc;          /* PORT C low 16 bits (to find the Hall pins: turn the shaft by hand)      */
    uint16_t sector;         /* index 0..5 of the current sector in the calibrated sequence             */
    uint16_t tableOk;        /* 1 = seq / edge table valid                                              */
    float theta;             /* Hall angle used for the dq transforms [rad el]                          */
    float omega;             /* speed [rad/s el]                                                        */
    float rpm;               /* speed [rpm mech]                                                        */
    float calTheta;          /* forced field angle during the calibration [rad el]                      */
    uint16_t seq0; uint16_t seq1; uint16_t seq2; uint16_t seq3; uint16_t seq4; uint16_t seq5;   /* Hall codes in the order of rising electrical angle */
    float edge0; float edge1; float edge2; float edge3; float edge4; float edge5;/* angle at which sector k is entered (rising) [rad el] */
    uint32_t edges;          /* number of transitions since the start                                   */
} MCF_HALL;

#define MCF_QEI_MAGIC 0x51E1u

enum
{
    MCF_QEI_IDLE = 0,       /* run = 0: zero current                                                      */
    MCF_QEI_ALIGN,          /* calibration: d current holds the rotor at electrical angle 0               */
    MCF_QEI_CAL_DIR,        /* calibration: field turns one electrical revolution, counting direction and ratio are checked */
    MCF_QEI_SETTLE,         /* calibration: rotor settles at electrical angle 0 again, the zero count is taken */
    MCF_QEI_RUN,            /* current loop (or speed loop) on the encoder angle                          */
    MCF_QEI_FAIL            /* see mcf.qei.error; run = 0 clears it                                       */
};    /* MCF_QEI_STATE */

enum
{
    MCF_QEI_ERR_NONE = 0,
    MCF_QEI_ERR_PARAM,           /* counts per revolution or pole pairs not usable                             */
    MCF_QEI_ERR_NO_MOVE,         /* calibration: the count did not change (no encoder signal, wiring, supply)  */
    MCF_QEI_ERR_RATIO,           /* calibration: counts per electrical revolution differ from cpr / polePairs  */
    MCF_QEI_ERR_NO_ZERO,         /* calibrate = 0 but no valid zero count (zeroOk = 0)                         */
    MCF_QEI_ERR_SPEED            /* |speed| above 1.5 x maxRpm                                                 */
};    /* MCF_QEI_ERR */

/* Quadrature-encoder rotor position: mcf.test.operatingMode = MCF_OM_QEI (6, guard key required).
 * QEI1 reads A / B / INDEX on RC6 / RC7 / RC8 (the encoder connector; the board switch selects QEI or HALL for these
 * lines).  The position counter runs in modulo mode 0 ... cpr - 1 (cpr = counts per mechanical revolution after the
 * 4x decoding = 4 x lines).  run = 1 first calibrates: the rotor is aligned with a d current at electrical angle 0, the
 * field then turns one electrical revolution forward (counting direction and counts per electrical revolution are
 * checked against cpr / pole pairs), and the count at the end is the electrical zero.  The angle is then
 *     theta = dir * (count - zero) / cpr * 2 pi * polePairs + offset.
 * The zero and direction can also be written by hand (calibrate = 0), e.g. to repeat a run without the calibration. */
typedef struct
{
    uint16_t magic;          /* MCF_QEI_MAGIC when the firmware has this struct                        */

    /* ---------------- commands / settings ------------------------- */
    uint16_t run;            /* 1 = start (calibration, then encoder loop), 0 = stop / clear a failure  */
    uint16_t calibrate;      /* 1 = calibrate at every start, 0 = use zero / dir                        */
    uint16_t speedLoop;      /* 1 = speed loop (speedCmdRpm), 0 = torque current iqCmd                  */
    uint16_t swapAB;         /* 1 = swap the A and B inputs of the decoder                              */
    uint16_t useIndex;       /* 1 = capture the position at every index pulse (monitor idxPos)          */
    uint32_t cpr;            /* counts per mechanical revolution (4 x encoder lines), 4 ... 65535       */
    int16_t  dir;            /* +1 / -1: counting direction for rising electrical angle (calibration result) */
    uint16_t speedCycles;    /* speed measured over this many control cycles (20 kHz)                   */
    float speedFilt;         /* speed low-pass coefficient per measurement, 0.02 ... 1                  */
    float iqCmd;             /* torque current command [A] (speedLoop = 0)                              */
    float idCmd;             /* d current command [A] (speedLoop = 0)                                   */
    float speedCmdRpm;       /* mechanical speed command [rpm] (speedLoop = 1)                          */
    float iSlew;             /* current command slew [A/s]                                              */
    float maxRpm;            /* speed limit [rpm mech]: torque is tapered to zero towards it            */
    float calCurrent;        /* d current during the calibration [A]                                    */
    float calRate;           /* calibration field speed [rad/s electrical]                              */
    float offset;            /* added to the encoder angle [rad el] (manual fine adjustment)            */
    uint16_t posLoop;        /* 1 = position loop on top of the speed loop (needs speedLoop = 1)        */
    float posKp;             /* position PID, proportional gain [1/s]: speed command = posKp * error ... */
    float posKi;             /*   + posKi * integral of the error [1/s^2]                               */
    float posKd;             /*   - posKd * measured speed [1] (derivative without a kick at a step)    */
    float posSpeedMax;       /* speed limit of the position loop [rpm mech]                             */
    float posCmd;            /* position command [deg mech, multi-turn, 0 = position at the start]      */

    /* ---------------- results / monitor ----------------------------- */
    uint16_t state;          /* MCF_QEI_STATE                                                           */
    uint16_t error;          /* MCF_QEI_ERR_*                                                           */
    uint16_t zeroOk;         /* 1 = zero count valid                                                    */
    uint32_t pos;            /* position counter 0 ... cpr - 1                                          */
    uint32_t zero;           /* count at electrical angle 0 (calibration result)                        */
    uint32_t idxPos;         /* position captured at the last index pulse (useIndex = 1)                */
    uint32_t cprApplied;     /* modulo range actually programmed into the QEI module                    */
    float ratio;             /* calibration: measured / expected counts per electrical revolution       */
    float theta;             /* encoder angle used for the dq transforms [rad el]                       */
    float omega;             /* speed [rad/s el]                                                        */
    float rpm;               /* speed [rpm mech]                                                        */
    float calTheta;          /* forced field angle during the calibration [rad el]                      */
    float posAct;            /* multi-turn position since the start of the run [deg mech]               */
    float posErr;            /* position error of the position loop [deg mech]                          */
    float posInteg;          /* integral part of the position PID [rpm mech]                            */
    uint16_t inPos;          /* 1 = position loop within one encoder count of posCmd                    */
    float speedRef;          /* speed command given to the speed loop [rpm mech]                        */
} MCF_QEI;

typedef struct
{
    /* ---------------- commands (writable over X2Cscope) -------------- */
    struct
    {
        uint16_t remote;          /* 0: pot + buttons on the board, 1: use the two values below */
        uint16_t runRemote;       /* remote: 1 = run, 0 = stop                                   */
        float    speedRefRpmRemote;/* remote: mechanical speed reference [rpm], sign = direction  */
        uint16_t clearFault;      /* write 1 to acknowledge a fault                              */
    } cmd;

    /* ---------------- measurements, all SI --------------------------- */
    struct
    {
        float vdc;                /* DC bus voltage [V]                  */
        float ia; float ib; float ic;         /* phase currents [A]                  */
        MCF_AB iab;               /* alpha/beta currents [A]             */
        MCF_DQ idq;               /* d/q currents [A]                    */
        float iMag;               /* |idq| [A]                           */
        float temperatureC;       /* reserved                            */
        float potNorm;            /* potentiometer 0..1                  */
        uint16_t rawIa; uint16_t rawIb; uint16_t rawVdc;   /* raw ADC counts (diagnostics) */
    } meas;

    /* ---------------- ADC calibration ------------------------------- */
    struct
    {
        float offsetA; float offsetB;   /* zero-current offsets [raw counts]   */
        float gainA; float gainB;       /* per-core gain compensation (~1.0)   */
        float sumA; float sumB; float sumGA; float sumGB;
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
        MCF_DQ idqCmd;            /* idqRef + test perturbation [A]      */
        MCF_DQ vdqCmd;            /* current-loop output [V]             */
        MCF_DQ vdq;               /* dq voltage applied (vdqCmd + test perturbation) [V] */
        MCF_AB vab;               /* alpha/beta voltage command [V]      */
        MCF_AB vabApplied;        /* voltage applied last cycle (from duties) [V] */
        MCF_ABC vabc;
        MCF_ABC duty;             /* 0..1 */
        float vLimit;             /* dq voltage limit [V]                */
        MCF_PI piD; MCF_PI piQ; MCF_PI piW;
        uint16_t velDiv;
        int8_t   direction;
    } ctl;

    /* ---------------- PLL back-EMF estimator ------------------------ */
    struct
    {
        MCF_AB iabHist[MCF_PLL_LS_DECIM];
        uint16_t histIdx;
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
        bool  enable;             /* startup sequence may progress       */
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
        bool      hwFaultPending;
        uint16_t  isrCount;
        uint16_t  mainCount;
        uint16_t  bootRequest;    /* MCF_BOOT_REQUEST_KEY: reset into the boot loader (firmware update over UART) */
    } sys;

    /* ---------------- test harness (see mcf_test.h) ----------------- */
    volatile MCF_TEST    test;
    volatile MCF_SYSTEST systest;

    /* ---------------- local user interface (1 ms tick) -------------- */
    struct
    {
        bool     btn1; bool btn2;      /* debounced */
        uint16_t db1; uint16_t db2;
        bool     runEnable;       /* button 1: run enabled (pot mode)                    */
        float    speedRpm;        /* from pot, mech [rpm], signed: centre = 0, + / - = direction */
    } ui;

    /* ---------------- estimator parameters (keep last) -------------- */
    volatile MCF_EST_PAR estPar;

    /* ---------------- cogging compensation (after estPar on purpose) --- */
    volatile MCF_COG cog;

    /* ---------------- motor run-time parameters (last on purpose) ----- */
    volatile MCF_MOT_PAR mot;

    /* ---------------- HFI test, see MCF_HFI (after mot on purpose) ---- */
    volatile MCF_HFI hfi;

    /* ---------------- dead-time compensation (after hfi on purpose) ---- */
    volatile MCF_DTC dtc;

    /* ---------------- Hall-sensor rotor position (last on purpose) ----- */
    volatile MCF_HALL hall;

    /* ---------------- quadrature-encoder rotor position (last on purpose) ----- */
    volatile MCF_QEI qei;
} MCF_DATA;

extern MCF_DATA mcf;

void MCF_Init(void);
void MCF_MainLoop(void);
void MCF_IsrStep(void);              /* called from the ADC interrupt */
void MCF_TickStep(void);             /* called every 1 ms             */

#endif /* MCF_H */
