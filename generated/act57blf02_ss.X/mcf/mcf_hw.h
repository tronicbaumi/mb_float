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
 *   hallPort          the input port word that holds this motor's three Hall lines (bits: cfg hallPinA/B/C);
 *                     NULL when the inverter has no Hall inputs (Hall operation is then refused with MCF_FLT_HALL)
 *   qeiCount          position count of this motor's quadrature encoder decoder, 0 ... cpr - 1 (NULL: no encoder)
 *   qeiSetup          program the decoder: modulo range cpr (counts per mechanical revolution), A / B swapped,
 *                     count reset to 0 and the module on (called at power-up and after a change while stopped)
 *   adcIc             phase C current, as adcIa (NULL when the inverter has two phase shunts: no three-phase measurement)
 *   adcIbusTrigger    single shunt: the two DC-link sample instants, timer counts in the SECOND half of the next PWM period
 *   adcIbus           the two DC-link current samples of the last period, raw left-aligned unsigned 16-bit counts
 *   pwmDutyDual       single shunt: on-time of each phase before (rise) and after (fall) the centre of the next period
 *                     (all three NULL when the inverter has no DC-link sensing: no single-shunt measurement)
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
    uint32_t (*hallPort)(void);
    uint32_t (*qeiCount)(void);
    void     (*qeiSetup)(uint32_t cpr, bool swapAB);
    void     (*init)(void);
    void     (*start)(void);
    void     (*adcIbusTrigger)(const uint16_t counts[2]);
    void     (*adcIbus)(uint16_t raw[2]);
    void     (*pwmDutyDual)(const uint16_t rise[3], const uint16_t fall[3]);
    uint16_t (*adcIc)(void);
} MCF_MOTOR_HW;

#endif /* MCF_HW_H */
