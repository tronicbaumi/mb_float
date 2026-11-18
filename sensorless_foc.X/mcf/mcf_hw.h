/**
 * mcf_hw.h -- hardware interface of ONE motor (one three-phase inverter)
 *
 * The control code (mcf_motor.c) never touches a peripheral: it only calls these functions through the
 * MCF_MOTOR_HW table of its motor.  Each motor has its own binding file mcf_hw_mK.c that fills the table and
 * owns the motor's ADC interrupt (one ISR per motor).
 *
 * Binding contract (all functions are called from the motor's own ISR unless noted):
 *   adcIa / adcIb     phase current samples of this inverter, raw left-aligned unsigned 16-bit counts (bias at mid scale)
 *   adcVdc            DC bus voltage sample, raw counts
 *   adcRefA / adcRefB reading of a known reference per ADC core (gain compensation during the offset calibration)
 *   pwmDuty           write the three duty registers [timer counts] (applied at the next PWM period)
 *   pwmOff            all six transistors off (fault, coast)
 *   pwmMinimalImpact  upper off, lower on for the minimum time: bootstrap capacitors stay charged, no torque
 *   pwmEnableMinDuty  outputs enabled, all phases at the minimum duty (start of an active state)
 *   pwmBootstrapBegin / pwmBootstrapPhase(k)   power-up bootstrap charging, one phase k = 0, 1, 2 at a time
 *   pwmFaultActive    the hardware fault input (comparator / PCI) is latched
 *   pwmFaultClearBegin / pwmFaultClearEnd      clear the latched hardware fault
 *   init              peripheral set-up of this inverter (called once from MCF_Init, interrupts still off)
 *   start             start PWM / ADC trigger chain and enable this motor's interrupt (called once, last)
 */
#ifndef MCF_HW_H
#define MCF_HW_H

#include <stdint.h>
#include <stdbool.h>

typedef struct
{
    uint16_t index;                               /* motor number 0 ... MCF_NUM_MOTORS-1                */
    bool     bound;                               /* false: skeleton binding (motor stays in INIT)      */
    uint16_t (*adcIa)(void);
    uint16_t (*adcIb)(void);
    uint16_t (*adcVdc)(void);
    uint16_t (*adcRefA)(void);
    uint16_t (*adcRefB)(void);
    void     (*pwmDuty)(const uint16_t counts[3]);
    void     (*pwmOff)(void);
    void     (*pwmMinimalImpact)(void);
    void     (*pwmEnableMinDuty)(void);
    void     (*pwmBootstrapBegin)(void);
    void     (*pwmBootstrapPhase)(uint16_t phase);
    bool     (*pwmFaultActive)(void);
    void     (*pwmFaultClearBegin)(void);
    void     (*pwmFaultClearEnd)(void);
    void     (*init)(void);
    void     (*start)(void);
} MCF_MOTOR_HW;

#endif /* MCF_HW_H */
