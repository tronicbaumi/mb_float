"""one-off patch: compile-time motor constants in mcf.c -> run-time block mcf.mot"""
import sys

p = sys.argv[1]
s = open(p, encoding="utf-8").read()


def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, (old[:80], n)
    s = s.replace(old, new)


rep("""static inline float sqrtPos(float x)""", """/* conversion factors from the run-time pole pairs (MotParUpdate) */
static float elPerRpm = MCF_RPM_TO_RADS * MCF_POLE_PAIRS;      /* rpm mech -> rad/s el */
static float rpmPerEl = 1.0f / (MCF_RPM_TO_RADS * MCF_POLE_PAIRS);

static void MotParUpdate(void)
{
    float pp = mcf.mot.polePairs;
    if (!(pp >= 1.0f)) pp = 1.0f;                  /* also catches NaN */
    if (pp > 100.0f)   pp = 100.0f;
    elPerRpm = MCF_RPM_TO_RADS * pp;
    rpmPerEl = 1.0f / elPerRpm;
}

static inline float sqrtPos(float x)""")

# estimator
rep("const bool lowSpeed = absf(mcf.est.omega) < MCF_PLL_LS_THRESHOLD;", "const bool lowSpeed = absf(mcf.est.omega) < mcf.mot.lsThreshold;")
rep("const float dLim  = MCF_PLL_DI_LIMIT * dtN;", "const float dLim  = mcf.mot.diLimit * dtN;")
rep("const bool negateEsd = (absf(mcf.est.omega) > MCF_PLL_BASE_SPEED)", "const bool negateEsd = (absf(mcf.est.omega) > mcf.mot.baseSpeed)")
rep("const float flux = (mcf.estPar.flux > 1.0e-3f) ? mcf.estPar.flux : MCF_FLUX_E;",
    "const float flux = (mcf.estPar.flux > 1.0e-6f) ? mcf.estPar.flux : MCF_FLUX_E;   /* guards against 0 / garbage only */")

# startup
rep("mcf.start.iNominal = MCF_ST_CURRENT * (float)direction;", "mcf.start.iNominal = mcf.mot.stCurrent * (float)direction;")
rep("""    if (force || (absf(mcf.start.omega) > MCF_ST_DAMP_THRESH))
    {
        const float d = clampf((mcf.start.omega - mcf.est.omega) * MCF_ST_DAMP_GAIN,
                               -MCF_ST_DAMP_IQMAX, MCF_ST_DAMP_IQMAX);""",
    """    if (force || (absf(mcf.start.omega) > mcf.mot.stDampThresh))
    {
        const float lim = mcf.mot.stDampIqMax;
        const float d = clampf((mcf.start.omega - mcf.est.omega) * mcf.mot.stDampGain, -lim, lim);""")
rep("""        const float d = mcf.start.iNominal - *iqCmd;
        if (absf(d) <= MCF_ST_RAMP_A_PER_ISR)""", """        const float d = mcf.start.iNominal - *iqCmd;
        const float rampStep = mcf.mot.stRamp * MCF_TS;
        if (absf(d) <= rampStep)""")
rep("iqNext = *iqCmd + ((d > 0.0f) ? MCF_ST_RAMP_A_PER_ISR : -MCF_ST_RAMP_A_PER_ISR);", "iqNext = *iqCmd + ((d > 0.0f) ? rampStep : -rampStep);")
rep("""        if (absf(mcf.start.omega) >= MCF_ST_VEL_THRESH0) mcf.start.state = MCF_SU_ACCEL1;
        else mcf.start.omega += MCF_ST_ACCEL0 * dir * MCF_TS;""", """        if (absf(mcf.start.omega) >= mcf.mot.stOmega0) mcf.start.state = MCF_SU_ACCEL1;
        else mcf.start.omega += mcf.mot.stAccel0 * dir * MCF_TS;""")
rep("""        if (absf(mcf.start.omega) >= MCF_ST_VEL_THRESH1)""", """        if (absf(mcf.start.omega) >= mcf.mot.stOmega1)""")
rep("else mcf.start.omega += MCF_ST_ACCEL1 * dir * MCF_TS;", "else mcf.start.omega += mcf.mot.stAccel1 * dir * MCF_TS;")
rep("if ((absf(mcf.start.torqueCmd) <= MCF_ST_RAMPDOWN_END_I) ||", "if ((absf(mcf.start.torqueCmd) <= mcf.mot.stRampdownEndI) ||")

# cogging
rep("""#define MCF_COG_BW      (MCF_KP_IQ / MCF_LQ)
""", "")
rep("""    const float w   = absf(mcf.est.omega);
    const float rpm = w * (1.0f / (MCF_RPM_TO_RADS * MCF_POLE_PAIRS));
    cogFade = 1.0f - clampf((rpm - MCF_COG_RPM_FULL) * (1.0f / (MCF_COG_RPM_ZERO - MCF_COG_RPM_FULL)), 0.0f, 1.0f);
    for (uint16_t i = 0u; i < MCF_COG_NH; i++)
    {
        const float om = (float)(i + 1u) * w;
        const float x  = om * (1.0f / MCF_COG_BW);""",
    """    const float w   = absf(mcf.est.omega);
    const float rpm = w * rpmPerEl;
    const float full = mcf.mot.cogRpmFull, zero = mcf.mot.cogRpmZero;
    cogFade = (zero > full) ? (1.0f - clampf((rpm - full) / (zero - full), 0.0f, 1.0f)) : ((rpm <= full) ? 1.0f : 0.0f);
    /* current-loop bandwidth Kp/L of the q axis (run-time gain and estimator model) */
    const float l0 = mcf.estPar.l0;
    const float bw = (l0 > 1.0e-7f) ? (mcf.ctl.piQ.kp / l0) : (MCF_KP_IQ / MCF_LQ);
    const float invBw = (bw > 1.0f) ? (1.0f / bw) : 1.0f;
    for (uint16_t i = 0u; i < MCF_COG_NH; i++)
    {
        const float om = (float)(i + 1u) * w;
        const float x  = om * invBw;""")
rep("const bool use = (absf(omega) * (1.0f / (MCF_RPM_TO_RADS * MCF_POLE_PAIRS)) >= mcf.cog.minRpm);",
    "const bool use = (absf(omega) * rpmPerEl >= mcf.cog.minRpm);")

# velocity loop
rep("""    mcf.ctl.piW.outMax =  MCF_IQ_MAX;
    mcf.ctl.piW.outMin = -MCF_IQ_MAX;
}""", """    mcf.ctl.piW.outMax =  mcf.mot.iqMax;
    mcf.ctl.piW.outMin = -mcf.mot.iqMax;
}""")
rep("""    const float cmdRpm = clampf(mcf.ctl.speedCmdRpm, -MCF_SPEED_MAX_RPM, MCF_SPEED_MAX_RPM);
    const float target = cmdRpm * (MCF_RPM_TO_RADS * MCF_POLE_PAIRS)""", """    const float vmax   = mcf.mot.speedMaxRpm;
    const float cmdRpm = clampf(mcf.ctl.speedCmdRpm, -vmax, vmax);
    const float target = cmdRpm * elPerRpm""")
rep("""    const float lim    = (slowing ? MCF_SPEED_DECEL_MECH : MCF_SPEED_ACCEL_MECH) * MCF_POLE_PAIRS * MCF_VEL_TS;""",
    """    const float lim    = (slowing ? mcf.mot.decelMech : mcf.mot.accelMech) * elPerRpm * (60.0f / MCF_TWO_PI) * MCF_VEL_TS;""")
rep("""    const float brakeMax = mcf.sys.regenBlock ? 0.0f : MCF_IQ_MAX;
    mcf.ctl.piW.outMax = (mcf.ctl.direction > 0) ? MCF_IQ_MAX : brakeMax;
    mcf.ctl.piW.outMin = (mcf.ctl.direction > 0) ? -brakeMax : -MCF_IQ_MAX;""", """    const float iqMax    = mcf.mot.iqMax;
    const float brakeMax = mcf.sys.regenBlock ? 0.0f : iqMax;
    mcf.ctl.piW.outMax = (mcf.ctl.direction > 0) ? iqMax : brakeMax;
    mcf.ctl.piW.outMin = (mcf.ctl.direction > 0) ? -brakeMax : -iqMax;""")

# commutation override with slew
rep("mcf.ctl.theta = wrapPi(mcf.ctl.theta + MCF_TestOverrideOmega(&mcf.test) * MCF_TS);",
    "mcf.ctl.theta = wrapPi(mcf.ctl.theta + MCF_TestOverrideOmega(&mcf.test, MCF_TS) * MCF_TS);")

# fault checks
rep("""        mcf.ctl.rpmEst = mcf.est.omega * (1.0f / (MCF_RPM_TO_RADS * MCF_POLE_PAIRS));

        if (absf(mcf.ctl.rpmEst) > MCF_FAULT_OVERSPEED_RPM)
            f |= MCF_FLT_OVERSPEED;""", """        mcf.ctl.rpmEst = mcf.est.omega * rpmPerEl;

        if (absf(mcf.ctl.rpmEst) > mcf.mot.overspeedRpm)
            f |= MCF_FLT_OVERSPEED;""")
rep("""    else if ((s == MCF_ST_TEST_ENABLE) || mcf.sys.coastTracking)
    {
        mcf.ctl.rpmEst = mcf.est.omega * (1.0f / (MCF_RPM_TO_RADS * MCF_POLE_PAIRS));
    }""", """    else if ((s == MCF_ST_TEST_ENABLE) && MCF_TestOverride(&mcf.test, MCF_TEST_OVERRIDE_COMMUTATION))
    {
        /* forced commutation: report (and limit) the speed being forced; the estimator may not be set up yet */
        mcf.ctl.rpmEst = mcf.test.overrideOmegaNow * rpmPerEl;
        if (absf(mcf.ctl.rpmEst) > mcf.mot.overspeedRpm)
            f |= MCF_FLT_OVERSPEED;
    }
    else if ((s == MCF_ST_TEST_ENABLE) || mcf.sys.coastTracking)
    {
        mcf.ctl.rpmEst = mcf.est.omega * rpmPerEl;
    }""")

# active states init: commutation slew starts at standstill
rep("""    mcf.ctl.theta = 0.0f;
    sincosOf(mcf.ctl.theta, &mcf.ctl.sc);
    mcf.sys.stallTimer = 0u;""", """    mcf.ctl.theta = 0.0f;
    sincosOf(mcf.ctl.theta, &mcf.ctl.sc);
    mcf.test.overrideOmegaNow = 0.0f;
    mcf.sys.stallTimer = 0u;""")

# stop tracking
rep("const float minOmega = MCF_STOP_TRACK_MIN_RPM * (MCF_RPM_TO_RADS * MCF_POLE_PAIRS);",
    "const float minOmega = mcf.mot.stopTrackMinRpm * elPerRpm;")

# tick: pot / remote limits
rep("""void MCF_TickStep(void)
{
""", """void MCF_TickStep(void)
{
    MotParUpdate();
    const float spMin = mcf.mot.speedMinRpm, spMax = mcf.mot.speedMaxRpm;
""")
rep("mcf.ui.speedRpm  = (pot - 0.5f) * 2.0f * MCF_SPEED_MAX_RPM;", "mcf.ui.speedRpm  = (pot - 0.5f) * 2.0f * spMax;")
rep("const float m = clampf(absf(r), MCF_SPEED_MIN_RPM, MCF_SPEED_MAX_RPM);", "const float m = clampf(absf(r), spMin, spMax);")
rep("const float thr    = active ? (0.7f * MCF_SPEED_MIN_RPM) : MCF_SPEED_MIN_RPM;", "const float thr    = active ? (0.7f * spMin) : spMin;")
rep("const float m = clampf(absf(u), MCF_SPEED_MIN_RPM, MCF_SPEED_MAX_RPM);", "const float m = clampf(absf(u), spMin, spMax);")

# init
rep("""    CogInit();
    mcf.ui.runEnable = false;""", """    CogInit();
    MotParInit();
    mcf.ui.runEnable = false;""")
rep("""/* ------------------------------------------------------------------ */
/* Init / main loop                                                    */
/* ------------------------------------------------------------------ */""", """/* ------------------------------------------------------------------ */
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
""")
open(p, "w", encoding="utf-8").write(s)
print("patched")
