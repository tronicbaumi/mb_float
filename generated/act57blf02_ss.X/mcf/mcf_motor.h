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
 * mcf_motor.h -- ONE FOC motor instance (floating point, SI units): sensorless, on the Hall sensors (MCF_HALL_BUILD) or
 *                on a quadrature encoder (MCF_QEI_BUILD)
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

#ifndef MCF_HALL_BUILD
#define MCF_HALL_BUILD 0u          /* application configuration written before the Hall support existed */
#endif
#ifndef MCF_QEI_BUILD
#define MCF_QEI_BUILD 0u           /* application configuration written before the encoder support existed */
#endif
#ifndef MCF_FW_BUILD
#define MCF_FW_BUILD 0u            /* application configuration written before the field weakening existed */
#endif
#ifndef MCF_MUSIC_BUILD
#define MCF_MUSIC_BUILD 0u         /* application configuration written before the music player existed */
#endif
#ifndef MCF_SS_BUILD
#define MCF_SS_BUILD 0u            /* application configuration written before the single-shunt measurement existed */
#endif
#if MCF_SS_BUILD
#include "mcf_shunt.h"
#endif
#ifndef MCF_AI_BUILD
#define MCF_AI_BUILD 0u            /* application configuration written before the neural speed controller existed */
#endif
#if MCF_AI_BUILD
#include "mcf_ai_speed.h"
#endif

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
    float    theta; float omega; float rpm;        /* HFI observer: angle [rad el], speed [rad/s el], speed [rpm mech] */
    float    err; float errF; float iqHf;          /* PLL input [rad], its magnitude filtered, q-axis HF current        */
    float    vInj; float pulseVnow;          /* injected voltage / pulse voltage now [V]                          */
    float    thetaDet; float aniso; float anisoExp; float polMetric;      /* initial position result                        */
    float    scanA[MCF_HFI_NDIR];      /* current rise along the 12 scan directions [A]                  */
    float    polA[2];                  /* summed current rise along +d / -d [A]                          */
    struct
    {
        float delta; float wh; float kHp; float kLp; float kInv; float kp; float ki; float accelEl;
        float kSqLp; float kSqDen;  /* square wave: demodulation low-pass coefficients per cycle */
        uint16_t k; uint16_t c; uint16_t hoCount; uint16_t fault; uint16_t hold;
        uint32_t retCount;        /* ISRs the estimator speed has been below the return speed */
        int16_t  sq;
        MCF_AB   i0; MCF_AB i1;
        MCF_SINCOS scOld;
        float    peak; float zr; float zi; float sumA; float ph; float iqLp; float iqLp2; float idLp; float idLp2; float num; float den;
    } x;
} MCF_HFI_DATA;
#endif

#if MCF_HALL_BUILD
/* Hall-sensor rotor position of one motor (visible and tunable over X2Cscope).
 * enable = 1: the motor starts in closed loop from standstill (no I-f startup, no minimum speed to reach): the angle is the
 * centre of the Hall sector at standstill, the sector boundary at every transition and, with interp = 1, the boundary plus
 * speed x time in between; the speed loop runs on the speed measured between the transitions.  The back-EMF estimator runs
 * alongside (errEst compares the two angles).  The signals below are updated in every control cycle, also while the motor
 * is stopped (turn the shaft by hand) and also with enable = 0 (monitor only, sensorless control). */
typedef struct
{
    /* ---- parameters (start values from the configuration; writable while the motor is stopped) ---- */
    uint16_t enable;          /* 1 = angle and speed from the Hall sensors (commutation, speed loop)         */
    uint16_t interp;          /* 1 = interpolate between the transitions with the measured speed, 0 = steps  */
    uint16_t invert;          /* XOR mask on the code (bit 0 = A, 1 = B, 2 = C)                             */
    uint16_t bitA; uint16_t bitB; uint16_t bitC;/* bit numbers of the Hall lines in the port word                              */
    float    offset;          /* added to the Hall angle [rad el]                                            */
    uint16_t seq0; uint16_t seq1; uint16_t seq2; uint16_t seq3; uint16_t seq4; uint16_t seq5;        /* Hall codes of the sectors in the order of rising angle */
    float    edge0; float edge1; float edge2; float edge3; float edge4; float edge5;  /* angle at which sector k is entered (rising) [rad el]   */
    float    simRpm;          /* TEST, only while the motor is stopped: != 0 replaces the Hall lines by the code of a
                                 virtual rotor turning at simRpm [rpm mech] (checks sequence, speed, interpolation) */
    /* ---- monitor: Hall signals ---- */
    uint16_t a; uint16_t b; uint16_t c;         /* the three Hall lines after invert, 0 / 1                                    */
    uint16_t code;            /* a | b << 1 | c << 2                                                         */
    uint16_t sector;          /* index 0 ... 5 of the sector in the table                                    */
    uint16_t valid;           /* 1 = code 1 ... 6 and a usable table                                         */
    uint16_t active;          /* 1 = the Hall angle drives the commutation now                               */
    uint16_t error;           /* MCF_HALL_ERR_* (last error; cleared by the next start)                      */
    uint16_t tableOk;         /* 1 = seq0..5 / edge0..5 usable                                               */
    uint16_t seqErrors;       /* skipped sectors counted                                                     */
    uint32_t port;            /* the raw port word (find the Hall lines: turn the shaft by hand)             */
    uint32_t edges;           /* transitions counted                                                         */
    /* ---- monitor: angle and speed ---- */
    float    thetaStep;       /* angle without interpolation: boundary at each transition, centre at standstill [rad el] */
    float    theta;           /* angle used for the commutation (interpolated with interp = 1) [rad el]      */
    float    omega;           /* speed from the time between transitions [rad/s el]                          */
    float    rpm;             /* speed [rpm mech]                                                            */
    float    period;          /* time between the last two transitions [s]                                   */
    float    errEst;          /* back-EMF estimator angle minus Hall angle [rad el] (while running, at speed) */
    float    simTheta;        /* TEST: angle of the virtual rotor [rad el]                                   */
    float    errSim;          /* TEST: theta minus simTheta [rad el] (interpolation error)                    */
    struct
    {
        uint16_t idx[8];      /* code -> sector index (6 = not in the table) */
        float    edge[6]; float span[6];
        uint16_t last; uint16_t prev; uint16_t fault; uint16_t div; uint16_t sim;
        int16_t  dir;
        uint32_t cnt;         /* control cycles since the last transition */
        float    omegaF;
        uint32_t ringCnt[6];  /* control cycles of the last six sectors crossed */
        float    ringSpan[6]; /* their widths [rad el] */
        uint16_t ringI; uint16_t ringN;
    } x;
} MCF_HALL_DATA;
#endif

#if MCF_QEI_BUILD
/* Quadrature-encoder rotor position of one motor (visible and tunable over X2Cscope).
 * enable = 1: angle = dir * (pos - zero) / cpr * 2 pi * polePairs + offset, speed from the count over speedCycles control
 * cycles.  An incremental encoder does not know the angle at power-up: the FIRST start after power-up finds the electrical
 * zero with a d current (alignI) at 90 deg el and then at 0 deg el, alignTicks each (the rotor moves at most half an
 * electrical revolution; the second step must move it by about cpr / (4 polePairs) counts in the calibrated direction, else
 * MCF_FLT_QEI before any closed loop).  Every start after that runs in closed loop from standstill right away (no I-f
 * startup, no minimum speed): the decoder keeps counting while the motor is stopped or coasts.  The signals below are
 * updated in every control cycle, also while the motor is stopped (turn the shaft by hand) and with enable = 0. */
typedef struct
{
    /* ---- parameters (start values from the configuration; writable while the motor is stopped) ---- */
    uint16_t enable;          /* 1 = angle and speed from the encoder (commutation, speed loop)           */
    uint16_t swapAB;          /* 1 = A / B swapped in the decoder (a change re-programs it, the zero is lost) */
    int16_t  dir;             /* +1 / -1: counting direction for rising electrical angle                  */
    uint16_t speedCycles;     /* speed window [control cycles]                                            */
    uint32_t cpr;             /* counts per mechanical revolution (4 x lines), 4 ... 65535                */
    float    offset;          /* added to the encoder angle [rad el]                                      */
    float    speedFilt;       /* speed low-pass per measurement 0.02 ... 1                                */
    float    alignI;          /* d current of the alignment [A]                                           */
    float    simRpm;          /* TEST, only while the motor is stopped: != 0 replaces the decoder by a virtual encoder
                                 turning at simRpm [rpm mech] (checks angle and speed measurement)        */
    uint16_t realign;         /* write 1 (while stopped): forget the zero, the next start aligns again    */
    /* ---- monitor ---- */
    uint16_t state;           /* MCF_QEI_STATE                                                            */
    uint16_t error;           /* MCF_QEI_ERR_* (last error)                                               */
    uint16_t zeroOk;          /* 1 = electrical zero known (after the first alignment since power-up)     */
    uint16_t active;          /* 1 = the encoder drives the commutation now                               */
    uint32_t pos;             /* position count 0 ... cpr - 1                                             */
    uint32_t zero;            /* count at electrical angle 0                                              */
    int32_t  alignMove;       /* counts moved by the second alignment step (expected dir * cpr / (4 pp))  */
    float    ratio;           /* alignMove / expected                                                     */
    float    theta;           /* encoder angle used for the commutation [rad el]                          */
    float    omega;           /* speed [rad/s el]                                                         */
    float    rpm;             /* speed [rpm mech]                                                         */
    float    posDeg;          /* multi-turn position since power-up / the alignment [deg mech]            */
    float    errEst;          /* back-EMF estimator angle minus encoder angle [rad el] (while running, at speed) */
    float    simTheta;        /* TEST: electrical angle of the virtual encoder [rad el]                   */
    float    errSim;          /* TEST: theta minus simTheta [rad el]                                      */
    struct
    {
        uint32_t cprApplied; uint32_t posPrev; uint32_t posLast; uint32_t simPos; uint32_t stuckCnt; uint32_t timer;
        int32_t  acc;         /* multi-turn count */
        uint16_t swapApplied; uint16_t cnt; uint16_t sim; uint16_t fault;
        float    omegaF; float simFrac;
    } x;
} MCF_QEI_DATA;

/* Position control of one motor on its encoder (visible and tunable over X2Cscope, also while running).
 * Cascade: position PID (every speed-loop period) -> speed command -> speed PI -> current PI.
 *     speedRef = kp * err + ki * integral(err) - kd * speed        [deg/s, shown in rpm]
 * THE ANGLE COMMAND IS refDeg: mechanical degrees, multi-turn (720 = two turns), sign = direction, on the scale of actDeg
 * (0 = electrical zero of the alignment after power-up, or the position where setZero was written).  While the loop is not
 * active refDeg follows actDeg: a start (or enable = 1) holds the present position and never jumps - write refDeg once
 * active = 1.  With enable = 1 the speed commands (remote speed, potentiometer) are ignored, run / stop work as before;
 * a stopped motor does not hold its position.  The speed command is limited to speedMax and, towards the target, to the speed
 * from which the ramp MCF_SPEED_DECEL_MECH can still stop in time.  Within one encoder count the error counts as 0 (inPos). */
typedef struct
{
    /* ---- command ---- */
    float    refDeg;          /* ANGLE COMMAND [deg mech, multi-turn], +-1e6                              */
    uint16_t setZero;         /* write 1: the present position becomes 0 deg (the motor does not move)    */
    /* ---- parameters (start values from the configuration; writable at any time) ---- */
    uint16_t enable;          /* 1 = position control, 0 = speed control (needs qei.enable = 1)           */
    float    kp;              /* proportional gain [1/s]                                                  */
    float    ki;              /* integral gain [1/s^2]; 0: the speed PI already removes the load error    */
    float    kd;              /* derivative gain [1] on the measured speed (no kick at a command step)    */
    float    speedMax;        /* speed limit while positioning [rpm mech]                                 */
    /* ---- monitor ---- */
    uint16_t active;          /* 1 = the position loop commands the speed now                             */
    uint16_t inPos;           /* 1 = within one encoder count of refDeg                                   */
    float    actDeg;          /* actual position [deg mech, multi-turn], also while stopped (= qei.posDeg) */
    float    errDeg;          /* refDeg - actDeg [deg mech], 0 within one count                           */
    float    pTerm; float iTerm; float dTerm;   /* the three parts of the PID output [rpm mech]                       */
    float    speedRef;        /* PID output: speed command to the speed loop [rpm mech]                   */
    struct
    {
        float refOk;          /* last usable refDeg                                                       */
        float decel;          /* deceleration the approach is planned with [deg/s^2]                      */
    } x;
} MCF_POS_DATA;
#endif

#if MCF_FW_BUILD
/* Field weakening of one motor (visible and tunable over X2Cscope, also while running).
 * Above the speed where the back-EMF reaches the voltage limit, the d current is made negative so that the stator flux
 * (flux + Ld id) and with it the voltage drops: voltage feedback - an integrator (every speed-loop period) drives idRef so
 * that u = |vdq| / vLimit stays at voltRatio; its gain bw * vLimit / (|omega| Ld) keeps the crossover at bw at every speed
 * (du/did ~ omega Ld / vLimit).  -idMax <= idRef <= 0; the speed PI may use the current left, iqLim = sqrt(iqMax^2 - id^2).
 * Below 30 % of the no-load base speed (vLimit / flux) idRef returns to 0 (at low speed the voltage is resistive: a
 * negative id would not help).  The field weakening also runs while the stopping motor coasts with the inverter on (zero
 * torque), so the back-EMF of a fast rotor stays below the bus voltage until the rotor is slow. */
typedef struct
{
    /* ---- parameters (start values from the configuration; writable at any time) ---- */
    uint16_t enable;          /* 1 = field weakening on                                               */
    float    voltRatio;       /* |vdq| / vLimit held (0.5 ... 0.99)                                   */
    float    bw;              /* crossover of the voltage loop [rad/s]                                */
    float    idMax;           /* largest negative d current (magnitude) [A], at most 0.95 x iqMax     */
    float    ld;              /* d inductance of the gain schedule [H]                                */
    /* ---- monitor ---- */
    uint16_t active;          /* 1 = idRef < 0 now                                                    */
    float    u;               /* |vdq| / vLimit, low-pass filtered (0.5 ms)                           */
    float    idRef;           /* d current reference of the field weakening [A] (<= 0)                */
    float    iqLim;           /* torque current left for the speed PI [A]                             */
    float    wBase;           /* no-load base speed vLimit / flux [rad/s el]                          */
} MCF_FW_DATA;
#endif

#if MCF_MUSIC_BUILD
/* Music through the motor (menu Options > EE of the MC tuner; visible and writable over X2Cscope).
 * The selected song plays over and over with gap seconds of silence in between: from the motor start until the motor is
 * stopped (whileRunning = 1), or from button 2 / play = k until button 2 again / play = 0.  Nothing plays after power-up.
 * A sinusoidal d current at the frequency of each note.  Motor STOPPED: on the fixed axis 0 deg el (zero mean torque: the
 * rotor does not turn, the windings and the rotor sound).  Motor RUNNING: added to the d current reference (no torque from
 * it, the speed is not disturbed); muted while starting / stopping.  A fault ends the song.  The songs are in
 * mcf_music_songs.h (from music_songs.json of the MC tuner). */
typedef struct
{
    /* ---- commands / parameters (writable at any time) ---- */
    uint16_t play;            /* write k = 1 ... songs: play song k over and over; 0 = stop                           */
    uint16_t select;          /* the song of the motor start and of button 2 (start value MCF_MUSIC_SELECT)           */
    float    gap;             /* silence between the repetitions [s] (0 ... 60, start value MCF_MUSIC_GAP)            */
    uint16_t songs;           /* number of songs in the firmware                                                      */
    float    amp;             /* d current amplitude [A] (at most the speed-PI current limit), start value MCF_MUSIC_AMP */
    float    tempo;           /* speed factor 0.25 ... 4 (1 = as written)                                             */
    uint16_t whileRunning;    /* 1 = the motor start plays the song, it goes on while the motor runs (MCF_MUSIC_RUNNING);
                                 0 = standstill only, a run command ends the song                                   */
    /* ---- monitor ---- */
    uint16_t active;          /* 1 while a song plays                                                                 */
    uint16_t mode;            /* 0 off, 1 standstill (the player drives the inverter), 2 on top of the running motor,
                                 3 muted (the motor starts / stops / coasts / runs on HFI - the song goes on)          */
    uint16_t song;            /* song playing (1 ...), 0 = none                                                       */
    uint16_t note;            /* index of the note playing                                                            */
    uint16_t played;          /* repetitions played to the end since power-up                                         */
    float    freq;            /* frequency of the note [Hz], 0 = rest                                                 */
    float    idRef;           /* d current reference now [A]                                                          */
    struct
    {
        float    phase; float dphase; float omega; float env; float envStep; float ticksPerMs;
        float    ff;          /* feed-forward voltage of the note [V]          */
        uint32_t t; uint32_t tOn; uint32_t tEnd; uint32_t rampTicks;
        uint16_t own;         /* 1 = the standstill player drives the inverter */
        uint16_t byRun;       /* 1 = started by the motor start: ends with the stop */
    } x;
} MCF_MUSIC_DATA;
#endif

/* modulation schemes (ctl.modulation, MCF_MODULATION): the zero-sequence voltage added to the three phase voltages */
enum
{
    MCF_MOD_SVM = 0,          /* min/max centring = space vector modulation with symmetrical zero vectors            */
    MCF_MOD_FLAT_TOP,         /* the most positive phase at the upper duty limit (DPWMMAX)                            */
    MCF_MOD_FLAT_BOTTOM,      /* the most negative phase at the lower duty limit (DPWMMIN)                            */
    MCF_MOD_THI,              /* sine + 1/6 third harmonic                                                           */
    MCF_MOD_FLAT60,           /* 60 deg flat (DPWM1): the phase with the largest |voltage| clamped around its peak    */
    MCF_MOD_SCHOERNER,        /* Schoerner (DPWM0): 60 deg clamp, shifted 30 deg after the peak                       */
    MCF_MOD_COUNT
};

typedef struct MCF_MOTOR_S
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
        float ia; float ib; float ic;         /* phase currents [A]                  */
        MCF_AB iab;               /* alpha/beta currents [A]             */
        MCF_DQ idq;               /* d/q currents [A]                    */
        float iMag;               /* |idq| [A]                           */
        float pElec;              /* electrical power [W] = 1.5 (v_alpha i_alpha + v_beta i_beta), amplitude-invariant Clarke;
                                     v = voltage applied in the previous cycle, i = current measured now; instantaneous
                                     (PWM ripple), 0 while the inverter is off - pwr.pElec is the filtered value */
        uint16_t rawIa; uint16_t rawIb; uint16_t rawVdc;   /* raw ADC counts (diagnostics) */
        uint16_t rawIc;                  /* phase C, three-phase measurement only */
    } meas;

    /* ---------------- power and energy --------------------------------
     * low-pass filtered (time constant pwr.tau) in every control cycle; 0 while the inverter is off.  From the
     * measured currents, the applied voltage and the motor model (Rs, flux, Ld, Lq of MCF_MOTOR_CFG): valid in RUNNING,
     * during the I-f startup the current is in the open-loop frame and torque / pMech are too high. */
    struct
    {
        float tau;                /* filter time constant [s], writable (0.001 ... 10), start value MCF_POWER_TAU      */
        float pElec;              /* electrical power into the motor terminals [W] (filtered meas.pElec); < 0 braking  */
        float pCu;                /* copper loss 1.5 Rs (id^2 + iq^2) [W]                                             */
        float torque;             /* electromagnetic torque 1.5 pp (flux + (Ld - Lq) id) iq [N m]                     */
        float pMech;              /* electromagnetic (air-gap) power = torque * mech. speed [W]; the shaft power is
                                     lower by friction and windage; < 0 braking                                       */
        float eff;                /* pMech / pElec while motoring (pElec > 1 W, pMech > 0), else 0 [1]                */
        float energyWh;           /* electrical energy into the motor since power-up or reset [Wh]; braking subtracts */
        uint16_t resetEnergy;     /* write 1: energyWh = 0                                                            */
        struct
        {
            float coef;           /* ts / tau                                                                         */
            float pCu; float torque; float pMech;   /* instantaneous values of this control cycle                                 */
            float accJ;           /* energy not yet in mWh [J]                                                        */
            int32_t mWh;          /* whole mWh                                                                        */
            float tauApplied;
        } x;
    } pwr;

    /* ---------------- ADC calibration ------------------------------- */
    struct
    {
        float offsetA; float offsetB;   /* zero-current offsets [raw counts]   */
        float gainA; float gainB;       /* per-core gain compensation (~1.0)   */
        float sumA; float sumB; float sumGA; float sumGB;
        float offsetC; float sumC;      /* phase C, three-phase measurement */
        uint32_t countC;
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
#if MCF_SS_BUILD
        MCF_AB vabNext;           /* single shunt: voltage of the duties that act from the next PWM period */
#endif
        MCF_ABC vabc;
        MCF_ABC duty;             /* 0..1 */
        float vLimit;             /* dq voltage limit [V]                */
        uint16_t modulation;      /* MCF_MOD_* (writable over X2Cscope, also while running) */
        float vZero;              /* zero-sequence voltage subtracted from the phase voltages [V] (monitor) */
        MCF_PI piD; MCF_PI piQ; MCF_PI piW;     /* gains (kp, ki) may be changed over X2Cscope */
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

#if MCF_SS_BUILD
    /* ---------------- single-shunt (DC-link) current measurement ----- */
    MCF_SHUNT_DATA ss;
#endif

#if MCF_AI_BUILD
    /* ---------------- neural speed controller ------------------------ */
    MCF_AI_DATA ai;
#endif

    /* ---------------- cogging compensation ---------------------------- */
    volatile MCF_COG cog;

#if MCF_HFI_BUILD
    /* ---------------- initial position detection + high-frequency injection - */
    MCF_HFI_DATA hfi;
#endif

#if MCF_HALL_BUILD
    /* ---------------- Hall sensors ------------------------------------------- */
    MCF_HALL_DATA hall;
#endif

#if MCF_QEI_BUILD
    /* ---------------- quadrature encoder ------------------------------------- */
    MCF_QEI_DATA qei;
    /* ---------------- position control on the encoder (angle command pos.refDeg) --- */
    MCF_POS_DATA pos;
#endif

#if MCF_FW_BUILD
    /* ---------------- field weakening ---------------------------------------- */
    MCF_FW_DATA fw;
#endif

#if MCF_MUSIC_BUILD
    /* ---------------- music through the motor (motor stopped) ---------------- */
    MCF_MUSIC_DATA music;
#endif

    /* ---------------- internal ------------------------------------------ */
    struct
    {
        float cogGc[MCF_COG_NH]; float cogGs[MCF_COG_NH];   /* inverse current-loop gain * cos/sin(lead) per harmonic */
        float cogFade;
        float cogWslow;
        uint16_t bootPhase;
    } x;

    const MCF_MOTOR_CFG *cfg;     /* constants of this motor           */
    const MCF_MOTOR_HW  *hw;      /* peripherals of this motor         */
} MCF_MOTOR;

#if MCF_AI_BUILD
/* the speed PI of mcf_motor.c, for the neural speed controller (mcf_ai_speed.c) */
float MCF_PiStep(MCF_PI *p, float ref, float meas, float ts);
#endif

void MCF_MotorInit(MCF_MOTOR *m, const MCF_MOTOR_CFG *cfg, const MCF_MOTOR_HW *hw);
void MCF_MotorIsrStep(MCF_MOTOR *m);                     /* from this motor's ADC interrupt  */
void MCF_MotorTick(MCF_MOTOR *m);                        /* every 1 ms (energy, parameters, remote commands) */
/* local user interface for a motor that is not in remote mode: run enable + signed pot speed [rpm];
 * dead zone around 0 stops, the other side of centre coasts down and restarts in the new direction */
void MCF_MotorPotCommand(MCF_MOTOR *m, bool runEnable, float speedRpm);
bool MCF_MotorIsActive(const MCF_MOTOR *m);

#endif /* MCF_MOTOR_H */
