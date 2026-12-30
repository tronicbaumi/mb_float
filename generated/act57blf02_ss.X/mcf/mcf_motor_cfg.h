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
 * mcf_motor_cfg.h -- configuration of ONE motor + inverter as a constant structure
 *
 * Every motor has its own mcf_config_mK.h (the identified / tuned values of that motor) and its own translation
 * unit mcf_cfg_mK.c that includes that header and then this one:
 *
 *     #include "mcf_config_m2.h"
 *     #include "mcf_motor_cfg.h"
 *     const MCF_MOTOR_CFG mcfCfgM2 = MCF_MOTOR_CFG_INIT;
 *
 * MCF_MOTOR_CFG_INIT uses the macro names of mcf_config.h; reciprocals and products are evaluated here by the
 * compiler, so the control code needs no divide in the ISR.  The structure type itself does not depend on any
 * configuration macro and is shared by all motors.
 */
#ifndef MCF_MOTOR_CFG_H
#define MCF_MOTOR_CFG_H

#include <stdint.h>
#include "mcf_types.h"

typedef struct
{
    /* timing */
    float    ts;                 /* control (ISR) period [s]                         */
    float    velTs;              /* speed-loop period [s]                            */
    uint16_t velDiv;             /* speed loop every velDiv ISRs                     */
    uint32_t initPhaseTicks;     /* bootstrap charging per phase [ISRs] (5 ms)        */
    /* PWM / modulator */
    float    pwmPeriodCounts;
    float    dutyMin; float dutyMax;
    float    vlimPerVdc;         /* phase-voltage limit / Vdc                        */
    uint16_t modulation;         /* start value of ctl.modulation (MCF_MOD_*)         */
    /* current measurement: MCF_ISENSE_TWO / _THREE phase shunts, _SINGLE DC-link shunt (mcf_shunt.h) */
    uint16_t iSense;
    float    ssMinWindowNs; float ssSampleDelayNs;
    float    ssSign;             /* +1 / -1: polarity of the DC-link current channel (not that of iSign) */
    /* neural speed controller (MCF_AI_BUILD, mcf_ai_speed.h; values from MC_tuner/ai_speed.py) */
    uint16_t aiEnable; uint16_t aiTrim;
    float    aiA;                /* torque gain at the measured inertia [(rad/s el)/s per A] */
    float    aiKi;               /* integrator gain [A/(rad/s el)/s]                          */
    float    aiOutA;             /* network output 1 [A]                                      */
    float    aiKmodel; float aiKlag;   /* per speed-loop step: reference model, speed feedback lag  */
    float    aiW[104];           /* 4-8-8-1 network weights                                   */
    /* analog front end */
    float    iPerCount;          /* A per ADC count                                  */
    float    iSign;              /* +1 / -1: polarity of the current channels        */
    float    vPerCount;          /* V per ADC count (DC bus)                         */
    float    adcRefNominal;      /* expected reading of the gain reference [counts]  */
    uint32_t offsetCalSamples;
    float    offsetCalRange;     /* allowed zero-current offset from mid scale [counts] */
    /* motor */
    float    polePairs;
    float    radPerRpmEl;        /* rpm mech -> rad/s el                              */
    float    rpmPerRadEl;
    float    rs;                 /* ohm (line-neutral)                               */
    float    ld;                 /* d inductance [H] (feed-forward of the music player) */
    float    invFlux;            /* 1 / flux linkage [rad/(V*s)]                      */
    /* power measurement (pwr.*) */
    float    pCuCoef;            /* 1.5 Rs [ohm]: copper loss = pCuCoef |idq|^2       */
    float    torqueFlux;         /* 1.5 pp flux [N m / A]                             */
    float    torqueRel;          /* 1.5 pp (Ld - Lq) [N m / A^2]: reluctance torque   */
    float    invPolePairs;       /* rad/s el -> rad/s mech                            */
    float    powerTau;           /* start value of pwr.tau [s]                        */
    float    iqMax;              /* speed-PI current limit [A]                       */
    float    speedMinRpm; float speedMaxRpm;
    float    accelLimEl; float decelLimEl;   /* speed-reference step per speed-loop period [rad/s el] */
    /* controllers (start values; the gains are copied into RAM and stay writable over X2Cscope) */
    float    kpId; float kiId; float kpIq; float kiIq; float kpW; float kiW;
    /* estimator */
    float    keCoef; float kvCoef;     /* filter coefficients per ISR                      */
    float    l0OverDt1; float l0OverDtN;
    float    dLim1; float dLimN;       /* di clamp per 1 / N samples [A]                   */
    float    lsThreshold;        /* rad/s el                                         */
    float    baseSpeed;          /* rad/s el                                         */
    /* I-f startup */
    float    stCurrent; float stRampPerIsr; float stRampupAngle; float stAlignDelta;
    float    stAccel0Step; float stAccel1Step;          /* acceleration * Ts [rad/s el per ISR] */
    float    stVel0; float stVel1; float stDampThresh; float stDampGain; float stDampIqMax;
    float    stRampdownStep;     /* exponential decay per ISR                         */
    float    stRampdownEndI; float stThetaDelta; float stThetaStep;
    /* cogging compensation */
    float    cogGain; float cogRpmMin; float cogRpmFull; float cogFadeSlope; float cogInvBw; float cogDelay;
    float    cogTable[2 * MCF_COG_NH];
    /* initial position detection + high-frequency injection start (MCF_HFI_BUILD) */
    float    hfiEnable; float hfiInjMode;          /* start values of hfi.enable / hfi.injMode (0 = square wave, 1 = sine) */
    float    hfiVh; float hfiFh; float hfiPllBw;         /* injection amplitude [V], sine frequency [Hz], PLL natural frequency [rad/s] */
    float    hfiZeta; float hfiCsComp;             /* PLL damping, cross-saturation compensation [rad/A] */
    float    hfiHandoverRpm;                 /* handover to the back-EMF estimator [rpm mech] */
    float    hfiReturnRpm;                   /* falling speed below which HFI takes over again [rpm mech], 0 = never (hysteresis) */
    uint32_t hfiReturnTicks;                 /* time below hfiReturnRpm before the return [ISRs]                          */
    uint32_t hfiHandoverTicks;               /* agreement time before the handover [ISRs]     */
    uint32_t hfiHoldTicks;                   /* standstill with the observer running before the torque [ISRs] */
    float    hfiLd; float hfiLq;                   /* inductances of the saliency model [H]         */
    float    hfiPulseV; float hfiPolV; float hfiPulseIMax; float hfiPolMin;
    uint16_t hfiPulseCycles; uint16_t hfiPolCycles; uint16_t hfiSettleCycles; uint16_t hfiPolInvert;
    /* Hall sensors (MCF_HALL_BUILD): start values of hall.*, writable over X2Cscope while the motor is stopped */
    float    hallEnable; float hallInterp;         /* 1 = angle + speed from the Hall sensors / interpolate between transitions */
    float    hallOffset;                     /* added to the Hall angle [rad el]                                   */
    uint16_t hallBitA; uint16_t hallBitB; uint16_t hallBitC;   /* bit numbers of the Hall lines in the port word (hw->hallPort)      */
    uint16_t hallInvert;                     /* XOR mask on the code A | B << 1 | C << 2                           */
    uint16_t hallSeq[6];                     /* Hall codes of the six sectors, in the order of rising angle        */
    float    hallEdge[6];                    /* electrical angle at which sector k is entered (rising) [rad el]     */
    /* quadrature encoder (MCF_QEI_BUILD): start values of qei.*, writable over X2Cscope while the motor is stopped */
    float    qeiEnable;                      /* 1 = angle + speed from the encoder                                  */
    uint32_t qeiCpr;                         /* counts per mechanical revolution (4 x lines)                        */
    int16_t  qeiDir;                         /* +1 / -1: counting direction for rising electrical angle (calibration) */
    uint16_t qeiSwapAB;                      /* 1 = A and B swapped in the decoder                                  */
    float    qeiOffset;                      /* added to the encoder angle [rad el]                                 */
    uint16_t qeiSpeedCycles;                 /* speed measured over this many control cycles                        */
    float    qeiSpeedFilt;                   /* speed low-pass per measurement 0.02 ... 1                           */
    float    qeiAlignI;                      /* d current of the alignment after power-up [A]                       */
    uint32_t qeiAlignTicks;                  /* duration of each of the two alignment steps [ISRs]                  */
    /* position control on the encoder (MCF_QEI_BUILD): start values of pos.*, writable over X2Cscope */
    float    posEnable;                      /* 1 = position PID on top of the speed loop, angle command pos.refDeg  */
    float    posKp; float posKi; float posKd;            /* PID gains [1/s], [1/s^2], [1]                                        */
    float    posSpeedMax;                    /* speed limit while positioning [rpm mech]                             */
    /* field weakening (MCF_FW_BUILD): start values of fw.*, writable over X2Cscope */
    float    fwEnable;                       /* 1 = negative d current above the voltage limit                       */
    float    fwVoltRatio;                    /* |vdq| / voltage limit held by the field weakening                    */
    float    fwBw;                           /* crossover of the voltage loop [rad/s]                                */
    float    fwIdMax;                        /* largest negative d current (magnitude) [A]                           */
    float    fwLd;                           /* d inductance of the gain schedule [H]                                */
    /* protection / supervision */
    float    faultIPeak; float faultIMag;
    uint32_t faultIMagTicks;
    float    overspeedRpm; float stallRatio;
    uint32_t stallTicks;
    float    vdcOver; float vdcUnder;
    float    regenMargin; float regenMax; float regenHyst; float supplyCoef;
    /* stop */
    float    stopTrackMinOmega;  /* rad/s el                                         */
    uint32_t stopTrackTicks; uint32_t stopCoastTicks;
} MCF_MOTOR_CFG;

/* ---------------------------------------------------------------------------------------------------------------
 * initializer from the mcf_config.h macros of the motor (include the motor's config header first)
 * --------------------------------------------------------------------------------------------------------------- */
/* configurations written before the return hysteresis existed: return at 0.6 x the handover speed */
#ifndef MCF_HFI_RETURN_RPM
#define MCF_HFI_RETURN_RPM   (0.6f * MCF_HFI_HANDOVER_RPM)
#endif
#ifndef MCF_HFI_RETURN_TIME
#define MCF_HFI_RETURN_TIME  0.050f
#endif
/* configurations written before the Hall sensor support existed: sensorless */
#ifndef MCF_HALL_ENABLE
#define MCF_HALL_ENABLE      0.0f
#endif
#ifndef MCF_HALL_INTERP
#define MCF_HALL_INTERP      1.0f
#endif
#ifndef MCF_HALL_OFFSET
#define MCF_HALL_OFFSET      0.0f
#endif
#ifndef MCF_HALL_BIT_A
#define MCF_HALL_BIT_A       6.0f
#define MCF_HALL_BIT_B       7.0f
#define MCF_HALL_BIT_C       8.0f
#endif
#ifndef MCF_HALL_INVERT
#define MCF_HALL_INVERT      0.0f
#endif
#ifndef MCF_HALL_SEQ0
#define MCF_HALL_SEQ0 0.0f
#define MCF_HALL_SEQ1 0.0f
#define MCF_HALL_SEQ2 0.0f
#define MCF_HALL_SEQ3 0.0f
#define MCF_HALL_SEQ4 0.0f
#define MCF_HALL_SEQ5 0.0f
#define MCF_HALL_EDGE0 0.0f
#define MCF_HALL_EDGE1 0.0f
#define MCF_HALL_EDGE2 0.0f
#define MCF_HALL_EDGE3 0.0f
#define MCF_HALL_EDGE4 0.0f
#define MCF_HALL_EDGE5 0.0f
#endif
#ifndef MCF_QEI_ENABLE
#define MCF_QEI_ENABLE       0.0f
#endif
#ifndef MCF_QEI_CPR
#define MCF_QEI_CPR          4000.0f
#endif
#ifndef MCF_QEI_DIR
#define MCF_QEI_DIR          1.0f
#endif
#ifndef MCF_QEI_SWAP_AB
#define MCF_QEI_SWAP_AB      0.0f
#endif
#ifndef MCF_QEI_OFFSET
#define MCF_QEI_OFFSET       0.0f
#endif
#ifndef MCF_QEI_SPEED_CYCLES
#define MCF_QEI_SPEED_CYCLES 100.0f
#endif
#ifndef MCF_QEI_SPEED_FILT
#define MCF_QEI_SPEED_FILT   0.4f
#endif
#ifndef MCF_QEI_ALIGN_I
#define MCF_QEI_ALIGN_I      3.0f
#endif
#ifndef MCF_QEI_ALIGN_TIME
#define MCF_QEI_ALIGN_TIME   0.3f
#endif
/* configurations written before the position control existed: speed control */
#ifndef MCF_POS_ENABLE
#define MCF_POS_ENABLE       0.0f
#endif
#ifndef MCF_POS_KP
#define MCF_POS_KP           10.0f
#endif
#ifndef MCF_POS_KI
#define MCF_POS_KI           0.0f
#endif
#ifndef MCF_POS_KD
#define MCF_POS_KD           0.0f
#endif
#ifndef MCF_POS_SPEED_MAX
#define MCF_POS_SPEED_MAX    500.0f
#endif
/* configurations written before the modulation choice existed: SVM */
#ifndef MCF_MODULATION
#define MCF_MODULATION       0.0f
#endif
#define MCF_ISENSE_TWO         0u
#define MCF_ISENSE_THREE       1u
#define MCF_ISENSE_SINGLE      2u
/* configurations written before the choice of the current measurement existed: two phase shunts */
#ifndef MCF_SHUNT_MODE
#define MCF_SHUNT_MODE         0.0f
#endif
#ifndef MCF_SS_MIN_WINDOW_NS
#define MCF_SS_MIN_WINDOW_NS   2000.0f
#endif
#ifndef MCF_SS_SIGN
#define MCF_SS_SIGN 1.0f
#endif
#ifndef MCF_SS_SAMPLE_DELAY_NS
#define MCF_SS_SAMPLE_DELAY_NS 1500.0f
#endif
/* configurations written before the neural speed controller existed: speed PI */
#ifndef MCF_AI_ENABLE
#define MCF_AI_ENABLE          0.0f
#define MCF_AI_TRIM            0.0f
#define MCF_AI_A               1.0f
#define MCF_AI_KI              0.0f
#define MCF_AI_OUT_A           0.0f
#define MCF_AI_KMODEL          0.1f
#define MCF_AI_KLAG            0.5f
#define MCF_AI_WEIGHTS         {0.0f}
#endif
/* configurations written before the field weakening existed: off */
#ifndef MCF_FW_ENABLE
#define MCF_FW_ENABLE        0.0f
#endif
#ifndef MCF_FW_VOLT_RATIO
#define MCF_FW_VOLT_RATIO    0.92f
#endif
#ifndef MCF_FW_BW
#define MCF_FW_BW            157.0796f
#endif
#ifndef MCF_FW_ID_MAX
#define MCF_FW_ID_MAX        (0.5f * MCF_IQ_MAX)
#endif
/* time constant of the power / torque filters (pwr.*) */
#ifndef MCF_POWER_TAU
#define MCF_POWER_TAU        0.1f
#endif
#define MCF_CFG_MIN_(a, b)  (((a) < (b)) ? (a) : (b))
#define MCF_CFG_TICKS_(t)    ((uint32_t)((t) / MCF_TS + 0.5f))

#define MCF_MOTOR_CFG_INIT {                                                                        \
    .ts = MCF_TS, .velTs = MCF_VEL_TS, .velDiv = MCF_VEL_LOOP_DIV,                                   \
    .initPhaseTicks = MCF_CFG_TICKS_(0.005f),                                                        \
    .pwmPeriodCounts = MCF_PWM_PERIOD_COUNTS, .dutyMin = MCF_DUTY_MIN, .dutyMax = MCF_DUTY_MAX,      \
    .vlimPerVdc = MCF_VLIM_PER_VDC, .modulation = (uint16_t)(MCF_MODULATION + 0.5f),                  \
    .iSense = (uint16_t)(MCF_SHUNT_MODE + 0.5f), .ssMinWindowNs = MCF_SS_MIN_WINDOW_NS,           \
    .ssSampleDelayNs = MCF_SS_SAMPLE_DELAY_NS, .ssSign = MCF_SS_SIGN,                                                       \
    .aiEnable = (uint16_t)(MCF_AI_ENABLE + 0.5f), .aiTrim = (uint16_t)(MCF_AI_TRIM + 0.5f),          \
    .aiA = MCF_AI_A, .aiKi = MCF_AI_KI, .aiOutA = MCF_AI_OUT_A, .aiKmodel = MCF_AI_KMODEL,           \
    .aiKlag = MCF_AI_KLAG, .aiW = MCF_AI_WEIGHTS,                                                       \
    .iPerCount = MCF_I_PER_COUNT, .iSign = MCF_I_SIGN, .vPerCount = MCF_V_PER_COUNT,                 \
    .adcRefNominal = MCF_ADC_REF_NOMINAL * MCF_ADC_COUNTS,                                           \
    .offsetCalSamples = MCF_OFFSET_CAL_SAMPLES, .offsetCalRange = MCF_OFFSET_CAL_RANGE,              \
    .polePairs = MCF_POLE_PAIRS, .radPerRpmEl = MCF_RPM_TO_RADS * MCF_POLE_PAIRS,                    \
    .rpmPerRadEl = 1.0f / (MCF_RPM_TO_RADS * MCF_POLE_PAIRS),                                        \
    .rs = MCF_RS, .ld = MCF_LD, .invFlux = 1.0f / MCF_FLUX_E, .iqMax = MCF_IQ_MAX,                   \
    .pCuCoef = 1.5f * MCF_RS, .torqueFlux = 1.5f * MCF_POLE_PAIRS * MCF_FLUX_E,                      \
    .torqueRel = 1.5f * MCF_POLE_PAIRS * (MCF_LD - MCF_LQ), .invPolePairs = 1.0f / MCF_POLE_PAIRS,   \
    .powerTau = MCF_POWER_TAU,                                                                       \
    .speedMinRpm = MCF_SPEED_MIN_RPM, .speedMaxRpm = MCF_SPEED_MAX_RPM,                              \
    .accelLimEl = MCF_SPEED_ACCEL_MECH * MCF_POLE_PAIRS * MCF_VEL_TS,                                \
    .decelLimEl = MCF_SPEED_DECEL_MECH * MCF_POLE_PAIRS * MCF_VEL_TS,                                \
    .kpId = MCF_KP_ID, .kiId = MCF_KI_ID, .kpIq = MCF_KP_IQ, .kiIq = MCF_KI_IQ,                      \
    .kpW = MCF_KP_W, .kiW = MCF_KI_W,                                                                \
    .keCoef = MCF_CFG_MIN_(MCF_PLL_KFILT_ESDQ * MCF_TS, 0.5f),                                       \
    .kvCoef = MCF_CFG_MIN_(MCF_PLL_KFILT_VEL * MCF_TS, 0.5f),                                        \
    .l0OverDt1 = MCF_L0 / MCF_TS, .l0OverDtN = MCF_L0 / ((float)MCF_PLL_LS_DECIM * MCF_TS),          \
    .dLim1 = MCF_PLL_DI_LIMIT * MCF_TS, .dLimN = MCF_PLL_DI_LIMIT * ((float)MCF_PLL_LS_DECIM * MCF_TS), \
    .lsThreshold = MCF_PLL_LS_THRESHOLD, .baseSpeed = MCF_PLL_BASE_SPEED,                            \
    .stCurrent = MCF_ST_CURRENT, .stRampPerIsr = MCF_ST_RAMP_A_PER_ISR,                              \
    .stRampupAngle = MCF_ST_RAMPUP_ANGLE, .stAlignDelta = MCF_ST_ALIGN_DELTA,                        \
    .stAccel0Step = MCF_ST_ACCEL0 * MCF_TS, .stAccel1Step = MCF_ST_ACCEL1 * MCF_TS,                  \
    .stVel0 = MCF_ST_VEL_THRESH0, .stVel1 = MCF_ST_VEL_THRESH1,                                      \
    .stDampThresh = MCF_ST_DAMP_THRESH, .stDampGain = MCF_ST_DAMP_GAIN, .stDampIqMax = MCF_ST_DAMP_IQMAX, \
    .stRampdownStep = MCF_ST_RAMPDOWN_RATE * MCF_TS, .stRampdownEndI = MCF_ST_RAMPDOWN_END_I,        \
    .stThetaDelta = MCF_ST_THETA_DELTA, .stThetaStep = MCF_ST_THETA_CONVERGE * MCF_TS,               \
    .cogGain = MCF_COG_GAIN, .cogRpmMin = MCF_COG_RPM_MIN, .cogRpmFull = MCF_COG_RPM_FULL,           \
    .cogFadeSlope = 1.0f / (MCF_COG_RPM_ZERO - MCF_COG_RPM_FULL),                                    \
    .cogInvBw = MCF_LQ / MCF_KP_IQ, .cogDelay = 1.5f * MCF_TS,                                       \
    .cogTable = MCF_COG_TABLE,                                                                       \
    .hfiEnable = MCF_HFI_ENABLE, .hfiInjMode = MCF_HFI_INJ_MODE, .hfiVh = MCF_HFI_VH, .hfiFh = MCF_HFI_FH,                     \
    .hfiPllBw = MCF_HFI_PLL_BW, .hfiZeta = MCF_HFI_PLL_ZETA, .hfiCsComp = MCF_HFI_CS_COMP,                                   \
    .hfiReturnRpm = MCF_HFI_RETURN_RPM, .hfiReturnTicks = MCF_CFG_TICKS_(MCF_HFI_RETURN_TIME),                                \
    .hfiHandoverRpm = MCF_HFI_HANDOVER_RPM, .hfiHandoverTicks = MCF_CFG_TICKS_(0.020f), .hfiHoldTicks = MCF_CFG_TICKS_(0.100f),                                      \
    .hfiLd = MCF_LD, .hfiLq = MCF_LQ, .hfiPulseV = MCF_HFI_PULSE_V, .hfiPolV = MCF_HFI_POL_V,                                \
    .hfiPulseIMax = MCF_HFI_PULSE_IMAX, .hfiPolMin = MCF_HFI_POL_MIN,                                                        \
    .hfiPulseCycles = (uint16_t)MCF_HFI_PULSE_CYCLES, .hfiPolCycles = (uint16_t)MCF_HFI_POL_CYCLES,                          \
    .hfiSettleCycles = (uint16_t)MCF_HFI_SETTLE_CYCLES, .hfiPolInvert = (uint16_t)MCF_HFI_POL_INVERT,                        \
    .hallEnable = MCF_HALL_ENABLE, .hallInterp = MCF_HALL_INTERP, .hallOffset = MCF_HALL_OFFSET,                             \
    .hallBitA = (uint16_t)MCF_HALL_BIT_A, .hallBitB = (uint16_t)MCF_HALL_BIT_B, .hallBitC = (uint16_t)MCF_HALL_BIT_C,        \
    .hallInvert = (uint16_t)MCF_HALL_INVERT,                                                                                 \
    .hallSeq = { (uint16_t)MCF_HALL_SEQ0, (uint16_t)MCF_HALL_SEQ1, (uint16_t)MCF_HALL_SEQ2,                                  \
                 (uint16_t)MCF_HALL_SEQ3, (uint16_t)MCF_HALL_SEQ4, (uint16_t)MCF_HALL_SEQ5 },                                \
    .hallEdge = { MCF_HALL_EDGE0, MCF_HALL_EDGE1, MCF_HALL_EDGE2, MCF_HALL_EDGE3, MCF_HALL_EDGE4, MCF_HALL_EDGE5 },              .qeiEnable = MCF_QEI_ENABLE, .qeiCpr = (uint32_t)MCF_QEI_CPR, .qeiDir = (MCF_QEI_DIR < 0.0f) ? -1 : 1,                        .qeiSwapAB = (uint16_t)MCF_QEI_SWAP_AB, .qeiOffset = MCF_QEI_OFFSET,                                                          .qeiSpeedCycles = (uint16_t)MCF_QEI_SPEED_CYCLES, .qeiSpeedFilt = MCF_QEI_SPEED_FILT,                                        .qeiAlignI = MCF_QEI_ALIGN_I, .qeiAlignTicks = MCF_CFG_TICKS_(MCF_QEI_ALIGN_TIME),                                       \
    .posEnable = MCF_POS_ENABLE, .posKp = MCF_POS_KP, .posKi = MCF_POS_KI, .posKd = MCF_POS_KD,       \
    .posSpeedMax = MCF_POS_SPEED_MAX,                                                                \
    .fwEnable = MCF_FW_ENABLE, .fwVoltRatio = MCF_FW_VOLT_RATIO, .fwBw = MCF_FW_BW, .fwIdMax = MCF_FW_ID_MAX,   \
    .fwLd = MCF_LD,                                                                                  \
    .faultIPeak = MCF_FAULT_I_PEAK, .faultIMag = MCF_FAULT_I_MAG,                                    \
    .faultIMagTicks = MCF_CFG_TICKS_(MCF_FAULT_I_MAG_TIME),                                          \
    .overspeedRpm = MCF_FAULT_OVERSPEED_RPM, .stallRatio = MCF_STALL_RATIO,                          \
    .stallTicks = MCF_CFG_TICKS_(MCF_STALL_TIME),                                                    \
    .vdcOver = MCF_VDC_OVERVOLTAGE, .vdcUnder = MCF_VDC_UNDERVOLTAGE,                                \
    .regenMargin = MCF_VDC_REGEN_MARGIN, .regenMax = MCF_VDC_REGEN_MAX, .regenHyst = MCF_VDC_REGEN_HYST, \
    .supplyCoef = MCF_TS / MCF_VDC_SUPPLY_TAU,                                                       \
    .stopTrackMinOmega = MCF_STOP_TRACK_MIN_RPM * MCF_RPM_TO_RADS * MCF_POLE_PAIRS,                  \
    .stopTrackTicks = MCF_CFG_TICKS_(MCF_STOP_TRACK_TIMEOUT),                                        \
    .stopCoastTicks = MCF_CFG_TICKS_(MCF_STOP_COAST_TIME),                                           \
}

/* checks of the motor configuration (in the including mcf_cfg_mK.c) */
#define MCF_MOTOR_CFG_CHECKS                                                                         \
    _Static_assert(MCF_PLL_LS_DECIM == MCF_LS_DECIM, "MCF_PLL_LS_DECIM must equal MCF_LS_DECIM of mcf_app_config.h"); \
    _Static_assert((MCF_LS_DECIM & (MCF_LS_DECIM - 1u)) == 0u, "MCF_LS_DECIM must be a power of 2");          \
    _Static_assert(MCF_VEL_LOOP_DIV >= 1u, "MCF_VEL_LOOP_DIV must be >= 1");

#endif /* MCF_MOTOR_CFG_H */
