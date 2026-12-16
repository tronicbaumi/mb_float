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
 * mcf_hw_m1.c -- hardware binding of MOTOR 1: MCLV-48V-300W inverter on the dsPIC33AK128MC106
 *
 * Maps the MCF_MOTOR_HW interface to the motorBench HAL (mcc_generated_files/motorBench/hal) and owns motor 1's
 * ADC interrupt (HAL_ADC_ISR = end of the phase-current conversion, triggered by the PWM).  This is the reference
 * for the bindings of further motors (mcf_hw_m2.c ...): same functions on other PWM generators / ADC channels.
 */
#include <xc.h>
#include "mcf_app.h"
#include "hal.h"
#include "diagnostics.h"

static uint16_t AdcIa(void)   { return HAL_ADC_ValuePhaseACurrent(); }
static uint16_t AdcIb(void)   { return HAL_ADC_ValuePhaseBCurrent(); }
static uint16_t AdcVdc(void)  { return HAL_ADC_ValueDCLinkVoltage(); }
static uint16_t AdcRefA(void) { return HAL_ADC_ValueUpperVoltageDivider(1); }
static uint16_t AdcRefB(void) { return HAL_ADC_ValueUpperVoltageDivider(2); }

static void PwmDuty(const uint16_t counts[3])
{
    uint16_t d[3] = { counts[0], counts[1], counts[2] };
    HAL_PWM_DutyCycleRegister_Set(d);
}

static void PwmOff(void) { HAL_PWM_Outputs_Disable(); }

/* upper FETs off, lower FETs on for the shortest permitted time: keeps the bootstrap capacitors charged
 * without driving the motor */
static void PwmMinimalImpact(void)
{
    HAL_PWM_LowerTransistorsOverride_Disable();
    HAL_PWM_LowerTransistorsDutyCycle_Set(HAL_PARAM_PWM_PERIOD_COUNTS, HAL_PARAM_MIN_LOWER_DUTY_COUNTS);
}

static void PwmEnableMinDuty(void)
{
    HAL_PWM_LowerTransistorsOverride_Disable();
    HAL_PWM_DutyCycle_SetIdentical(HAL_PARAM_MIN_DUTY_COUNTS);
    HAL_PWM_UpperTransistorsOverride_Disable();
}

static uint16_t bootDuty[3];

static void PwmBootstrapBegin(void)
{
    bootDuty[0] = bootDuty[1] = bootDuty[2] = (uint16_t)HAL_PARAM_PWM_PERIOD_COUNTS;
    HAL_PWM_UpperTransistorsOverride_Low();
    HAL_PWM_LowerTransistorsOverride_Disable();
    HAL_PWM_DutyCycle_Set(bootDuty);
}

/* bootstrap charge: one more phase each call (0, 1, 2), the earlier ones stay on */
static void PwmBootstrapPhase(uint16_t phase)
{
    if (phase == 0u) bootDuty[0] = bootDuty[1] = bootDuty[2] = (uint16_t)HAL_PARAM_PWM_PERIOD_COUNTS;
    if (phase < 3u)  bootDuty[phase] = (uint16_t)(HAL_PARAM_PWM_PERIOD_COUNTS - HAL_PARAM_MIN_LOWER_DUTY_COUNTS);
    HAL_PWM_DutyCycle_Set(bootDuty);
}

static bool PwmFaultActive(void)     { return HAL_PWM_FaultStatus_Get(); }
static void PwmFaultClearBegin(void) { HAL_PWM_FaultClearBegin(); }
static void PwmFaultClearEnd(void)   { HAL_PWM_FaultStatus_Clear(); HAL_PWM_FaultClearEnd(); }

/* Hall connector of the board: the port is device-specific (mcc_generated_files/system/pins.h of the device names it;
 * dsPIC33AK512MC510 DIM: PORT D, RD4/RD5/RD6), the bit numbers are in the motor configuration (MCF_HALL_PIN_A/B/C).
 * Default (dsPIC33AK128MC106 DIM): PORT C, RC6/RC7/RC8. */
#ifndef MCF_HALL_PORT
#define MCF_HALL_PORT   PORTC
#endif
static uint32_t HallPort(void) { return (uint32_t)MCF_HALL_PORT; }

/* quadrature encoder of the board (QEI1, encoder connector; MCC driver mcc_generated_files/qei) */
static uint32_t QeiCount(void) { return (uint32_t)HAL_QEI_PositionCountGet(); }

static void QeiSetup(uint32_t cpr, bool swapAB)
{
    MCC_QEI_Disable();
    HAL_QEI_CountsPerRevolutionSet((uint16_t)cpr);
    MCC_QEI_PositionCountWrite(0u);
    if (MCC_QEI_PhaseInputSwappedGet() != swapAB) MCC_QEI_PhaseInputSwappedSet(swapAB);
    HAL_QEI_Enable();
}

static void Init(void)
{
    HAL_PWM_SetPeriodIdentical(HAL_PARAM_PWM_PERIOD_COUNTS);
    HAL_PWM_SetDeadtimeIdentical_Motor1(HAL_PARAM_DEADTIME_COUNTS);
    HAL_PWM_SetADCTrigger();
    /* one ADC trigger (current sample + control step) every MCF_APP_CTRL_DIV PWM periods */
    PG1EVT1bits.ADTR1PS = (uint8_t)(MCF_APP_CTRL_DIV - 1u);
    HAL_PWM_DutyCycle_SetIdentical(HAL_PARAM_MIN_DUTY_COUNTS);
    HAL_PWM_Outputs_Disable();
    HAL_OpAmpsEnable();
    HAL_OpAmpsInputVoltageRangeSelect();
    HAL_InterruptPrioritySet();
    HAL_ADC_SignalsInit();
    HAL_ADC_ResolutionInit();
    HAL_ADC_Enable();
    HAL_ProfilingCounter_Start();
}

static void Start(void)
{
    HAL_PWM_ADCTrigger1AEnable();
    HAL_PWM_SelectMasterPhase();
    HAL_PWM_ModeDoubleUpdate();
    HAL_PWM_ModuleEnable();
    HAL_ADC_InterruptFlag_Clear();
    HAL_ADC_Interrupt_Enable();
}

const MCF_MOTOR_HW mcfHwM1 = {
    .index = 0u, .bound = true,
    .adcIa = AdcIa, .adcIb = AdcIb, .adcVdc = AdcVdc, .adcRefA = AdcRefA, .adcRefB = AdcRefB,
    .pwmDuty = PwmDuty, .pwmOff = PwmOff, .pwmMinimalImpact = PwmMinimalImpact, .pwmEnableMinDuty = PwmEnableMinDuty,
    .pwmBootstrapBegin = PwmBootstrapBegin, .pwmBootstrapPhase = PwmBootstrapPhase,
    .pwmFaultActive = PwmFaultActive, .pwmFaultClearBegin = PwmFaultClearBegin, .pwmFaultClearEnd = PwmFaultClearEnd,
    .hallPort = HallPort, .qeiCount = QeiCount, .qeiSetup = QeiSetup,
    .init = Init, .start = Start,
};

/* CPU load of the motor control algorithm [%]: duration of the ADC interrupt (profiling timer read at its start and
 * end) in percent of the control period (= time between two interrupts).  Instantaneous value of the last interrupt;
 * cpu_load_max holds the peak (write 0 to restart it).  Watch them with X2Cscope. */
volatile float cpu_load = 0.0f;
volatile float cpu_load_max = 0.0f;
/* PWM frequency and control (ISR = X2Cscope sampling) rate [Hz] of this build, read only (the MC tuner's pyX2Cscope tab
 * takes its scope time base from control_frequency) */
volatile float pwm_frequency = MCF_APP_PWM_HZ;
volatile float control_frequency = MCF_APP_PWM_HZ / (float)MCF_APP_CTRL_DIV;

/* motor 1's own interrupt: end of its phase-current conversion */
void __attribute__((interrupt, auto_psv)) HAL_ADC_ISR(void)
{
    static uint16_t tLast;
    MCF_MOTOR *m = &mcf.motor[0];
    const uint16_t t0 = HAL_ProfilingCounter_Get();
    HAL_TestpointGp1_Activate();
    MCF_MotorIsrStep(m);
    HAL_ADC_InterruptFlag_Clear();
    m->sys.isrTicks = (uint16_t)(HAL_ProfilingCounter_Get() - t0);   /* control step duration (profiling ticks) */
    m->sys.isrPeriodTicks = (uint16_t)(t0 - tLast);                   /* = one ISR period in the same ticks      */
    tLast = t0;
    if (m->sys.isrPeriodTicks != 0u)
    {
        cpu_load = 100.0f * (float)m->sys.isrTicks / (float)m->sys.isrPeriodTicks;
        if (cpu_load > cpu_load_max) cpu_load_max = cpu_load;
    }
    MCAF_DiagnosticsStepIsr();            /* X2Cscope sampling (motor 1's interrupt only) */
    HAL_WATCHDOG_Timer_Clear();
    HAL_TestpointGp1_Deactivate();
}
