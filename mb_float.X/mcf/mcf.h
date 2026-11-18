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

typedef struct { float a, b, c; }        MCF_ABC;
typedef struct { float alpha, beta; }    MCF_AB;
typedef struct { float d, q; }           MCF_DQ;
typedef struct { float sin, cos; }       MCF_SINCOS;

typedef struct
{
    float kp;        /* proportional gain               */
    float ki;        /* integral gain  [out/in/s]       */
    float integ;     /* integrator state (output units) */
    float outMin;
    float outMax;
    float out;       /* last output                     */
} MCF_PI;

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

/* Sensorless estimator parameters, adjustable at run time over X2Cscope (see pi_tuner).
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
    float a1, b1, a2, b2, a3, b3, a4, b4, a5, b5, a6, b6, a7, b7, a8, b8, a9, b9, a10, b10, a11, b11, a12, b12;   /* table [A]            */
    float rc1, rs1, rc2, rs2, rc3, rs3, rc4, rs4, rc5, rs5, rc6, rs6, rc7, rs7, rc8, rs8, rc9, rs9, rc10, rs10, rc11, rs11, rc12, rs12;   /* sum(speed ripple * cos / sin(h*theta)) [rad/s] */
} MCF_COG;

#define MCF_MOT_PAR_MAGIC 0x307Au

/* Motor-dependent run-time parameters (pole pairs, speed range, I-f startup, estimator thresholds).
 * Initialised from mcf_config.h; the PI tuner writes them for the motor under test so that one firmware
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
        float ia, ib, ic;         /* phase currents [A]                  */
        MCF_AB iab;               /* alpha/beta currents [A]             */
        MCF_DQ idq;               /* d/q currents [A]                    */
        float iMag;               /* |idq| [A]                           */
        float temperatureC;       /* reserved                            */
        float potNorm;            /* potentiometer 0..1                  */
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
        MCF_DQ idqCmd;            /* idqRef + test perturbation [A]      */
        MCF_DQ vdqCmd;            /* current-loop output [V]             */
        MCF_DQ vdq;               /* dq voltage applied (vdqCmd + test perturbation) [V] */
        MCF_AB vab;               /* alpha/beta voltage command [V]      */
        MCF_AB vabApplied;        /* voltage applied last cycle (from duties) [V] */
        MCF_ABC vabc;
        MCF_ABC duty;             /* 0..1 */
        float vLimit;             /* dq voltage limit [V]                */
        MCF_PI piD, piQ, piW;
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
    } sys;

    /* ---------------- test harness (see mcf_test.h) ----------------- */
    volatile MCF_TEST    test;
    volatile MCF_SYSTEST systest;

    /* ---------------- local user interface (1 ms tick) -------------- */
    struct
    {
        bool     btn1, btn2;      /* debounced */
        uint16_t db1, db2;
        bool     runEnable;       /* button 1: run enabled (pot mode)                    */
        float    speedRpm;        /* from pot, mech [rpm], signed: centre = 0, + / - = direction */
    } ui;

    /* ---------------- estimator parameters (keep last) -------------- */
    volatile MCF_EST_PAR estPar;

    /* ---------------- cogging compensation (after estPar on purpose) --- */
    volatile MCF_COG cog;

    /* ---------------- motor run-time parameters (last on purpose) ----- */
    volatile MCF_MOT_PAR mot;
} MCF_DATA;

extern MCF_DATA mcf;

void MCF_Init(void);
void MCF_MainLoop(void);
void MCF_IsrStep(void);              /* called from the ADC interrupt */
void MCF_TickStep(void);             /* called every 1 ms             */

#endif /* MCF_H */
