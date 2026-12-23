/* Host-side plant of test_pos_loop.py: runs the generated firmware's motor module (fw_template/mcf_motor.c, unchanged) against
 * a PMSM with inertia, friction, load torque and an incremental encoder.  The module reaches the hardware only through its
 * MCF_MOTOR_HW table, which is served by the model here.  Events "t:name:value" from the command line, CSV (1 ms) to stdout. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "mcf_motor.h"

extern const MCF_MOTOR_CFG mcfCfgM1;
static MCF_MOTOR m;
static double J = 4.45e-5, B = 2.0e-5, Tf = 0.01, Vdc = 24.0;
static double thm = 0.4, wm, id, iq, load, va, vb, vc;      /* thm: shaft angle at power-up [rad] */
static int off = 1, encDead, blocked;
static uint32_t encCpr = 1, encCount;
static int32_t encOrigin;

static double thEl(void) { return thm * mcfCfgM1.polePairs; }
static void abc(double *a, double *b)
{
    const double t = thEl(), al = id * cos(t) - iq * sin(t), be = id * sin(t) + iq * cos(t);
    *a = al;  *b = -0.5 * al + 0.8660254 * be;
}
static uint16_t adc(double i)
{
    double c = 32768.0 + mcfCfgM1.iSign * i / mcfCfgM1.iPerCount;
    return (uint16_t)(((int)(c < 0 ? 0 : (c > 65535 ? 65535 : c))) & 0xFFF0);          /* 12 bit, left aligned */
}
static uint16_t adcIa(void) { double a, b; abc(&a, &b); return adc(a); }
static uint16_t adcIb(void) { double a, b; abc(&a, &b); return adc(b); }
static uint16_t adcVdc(void) { return (uint16_t)(Vdc / mcfCfgM1.vPerCount); }
static uint16_t adcRef(void) { return (uint16_t)mcfCfgM1.adcRefNominal; }
static double dn[3];
static void duty(const uint16_t c[3]) { for (int k = 0; k < 3; k++) dn[k] = c[k] / (double)mcfCfgM1.pwmPeriodCounts; }
static void pwmOff(void) { off = 1; }
static void pwmOn(void) { off = 0; dn[0] = dn[1] = dn[2] = 0.5; }
static void nop(void) { }
static void phase(uint16_t k) { (void)k; }
static bool noFault(void) { return false; }
static int32_t rawCount(void) { return (int32_t)floor(thm / 6.283185307179586 * encCpr) * mcfCfgM1.qeiDir; }
static uint32_t qeiCount(void)
{
    if (!encDead) { int32_t d = (rawCount() - encOrigin) % (int32_t)encCpr; encCount = (uint32_t)(d < 0 ? d + (int32_t)encCpr : d); }
    return encCount;
}
static void qeiSetup(uint32_t cpr, bool swap) { (void)swap; encCpr = cpr; encOrigin = rawCount(); }
static const MCF_MOTOR_HW hw = {
    .bound = true, .adcIa = adcIa, .adcIb = adcIb, .adcVdc = adcVdc, .adcRefA = adcRef, .adcRefB = adcRef, .pwmDuty = duty,
    .pwmOff = pwmOff, .pwmMinimalImpact = pwmOff, .pwmEnableMinDuty = pwmOn, .pwmBootstrapBegin = nop,
    .pwmBootstrapPhase = phase, .pwmFaultActive = noFault, .pwmFaultClearBegin = nop, .pwmFaultClearEnd = nop,
    .qeiCount = qeiCount, .qeiSetup = qeiSetup, .init = nop, .start = nop };

static void plant(double dt)
{
    const MCF_MOTOR_CFG *c = &mcfCfgM1;
    const double pp = c->polePairs, flux = 1.0 / c->invFlux, Ld = c->hfiLd, Lq = c->hfiLq, R = c->rs;
    for (int s = 0; s < 10; s++)
    {
        const double h = dt / 10, t = thEl(), we = wm * pp;
        if (off) { id = iq = 0.0; }
        else
        {
            const double n = (va + vb + vc) / 3, al = va - n, be = (vb - vc) / 1.7320508;
            const double vd = al * cos(t) + be * sin(t), vq = -al * sin(t) + be * cos(t);
            const double did = (vd - R * id + we * Lq * iq) / Ld, diq = (vq - R * iq - we * (Ld * id + flux)) / Lq;
            id += h * did;  iq += h * diq;
        }
        const double te = 1.5 * pp * (flux + (Ld - Lq) * id) * iq - load - B * wm;
        if (blocked || (fabs(wm) < 1e-3 && fabs(te) <= Tf)) wm = 0.0;                   /* static friction */
        else
        {
            const double dir = (fabs(wm) >= 1e-3) ? (wm > 0 ? 1 : -1) : (te > 0 ? 1 : -1), w1 = wm + h * (te - dir * Tf) / J;
            wm = (wm * w1 < 0.0) ? 0.0 : w1;
        }
        thm += h * wm;
    }
}

static void event(const char *n, double v)
{
    if      (!strcmp(n, "run"))     m.cmd.runRemote = (uint16_t)v;
    else if (!strcmp(n, "remote"))  m.cmd.remote = (uint16_t)v;
    else if (!strcmp(n, "rpm"))     m.cmd.speedRefRpmRemote = (float)v;
    else if (!strcmp(n, "clear"))   m.cmd.clearFault = (uint16_t)v;
    else if (!strcmp(n, "ref"))     m.pos.refDeg = (float)v;
    else if (!strcmp(n, "enable"))  m.pos.enable = (uint16_t)v;
    else if (!strcmp(n, "kp"))      m.pos.kp = (float)v;
    else if (!strcmp(n, "ki"))      m.pos.ki = (float)v;
    else if (!strcmp(n, "kd"))      m.pos.kd = (float)v;
    else if (!strcmp(n, "vmax"))    m.pos.speedMax = (float)v;
    else if (!strcmp(n, "zero"))    m.pos.setZero = (uint16_t)v;
    else if (!strcmp(n, "load"))    load = v;
    else if (!strcmp(n, "vdc"))     Vdc = v;
    else if (!strcmp(n, "turn"))    thm += v * 0.017453292519943295;                    /* shaft turned by hand [deg] */
    else if (!strcmp(n, "encdead")) encDead = (int)v;
    else if (!strcmp(n, "block"))   blocked = (int)v;
    else if (!strcmp(n, "button"))  MCF_MotorPotCommand(&m, v != 0.0, 0.0f);            /* pot in the middle, button 1 */
    else { fprintf(stderr, "unknown event %s\n", n); exit(2); }
}

int main(int argc, char **argv)
{
    const double tEnd = atof(argv[1]);
    if (getenv("PLANT_J")) J = atof(getenv("PLANT_J"));
    double te[64], ve[64];  char ne[64][16];  int n = 0;
    for (int k = 2; k < argc && n < 64; k++, n++)
        if (sscanf(argv[k], "%lf:%15[^:]:%lf", &te[n], ne[n], &ve[n]) != 3) return 2;
    MCF_MotorInit(&m, &mcfCfgM1, &hw);
    const double ts = mcfCfgM1.ts;
    const int tick = (int)(0.001 / ts + 0.5);
    printf("t,ref,act,shaft,err,active,inpos,speedref,rpm,iq,state,faults,qeierr,iterm,dir\n");
    for (long i = 0; i * ts < tEnd; i++)
    {
        for (int k = 0; k < n; k++)
            if (te[k] >= 0 && i * ts >= te[k]) { event(ne[k], ve[k]); te[k] = -1; }
        va = dn[0] * Vdc;  vb = dn[1] * Vdc;  vc = dn[2] * Vdc;       /* the duties of the last step act in this period */
        MCF_MotorIsrStep(&m);
        if (i % tick == 0)
        {
            MCF_MotorTick(&m);
            printf("%.4f,%.5f,%.5f,%.5f,%.5f,%u,%u,%.3f,%.3f,%.4f,%d,%u,%u,%.3f,%d\n", i * ts, m.pos.refDeg, m.pos.actDeg,
                   thm * 57.29577951308232, m.pos.errDeg, m.pos.active, m.pos.inPos, m.pos.speedRef, wm * 9.549296585513721, iq,
                   (int)m.sys.state, m.sys.faults, m.qei.error, m.pos.iTerm, m.ctl.direction);
        }
        plant(ts);
    }
    return 0;
}
