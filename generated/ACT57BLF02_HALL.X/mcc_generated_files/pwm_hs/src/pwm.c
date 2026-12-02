/*******************************************************************************
* SOFTWARE LICENSE AGREEMENT
* 
* (c) [2024] Microchip Technology Inc. and its subsidiaries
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
 * PWM Generated Driver Source File
 * 
 * @file      pwm.c
 * 
 * @ingroup   pwmhsdriver
 * 
 * @brief     This is the generated driver source file for PWM driver
 *
 * @skipline @version   PLIB Version 1.3.1
 *
 * @skipline  Device : 
*/

/*disclaimer*/

// Section: Included Files


#include "../pwm.h"

// Section: File specific functions

static void (*PWM_GeneratorEOCEventHandler)(enum PWM_GENERATOR genNum) = NULL;

static void (*PWM_CommonEventHandler)(enum PWM_COMMON_EVENT event) = NULL;

// Section: Driver Interface

const struct PWM_HS_INTERFACE MCC_PWM = {
    .Initialize                     = &PWM_Initialize,
    .Deinitialize                   = &PWM_Deinitialize,
    .Disable                        = &PWM_Disable,
    .Enable                         = &PWM_Enable,
    .ModeSet                        = &PWM_ModeSet,
    .OutputModeSet                  = &PWM_OutputModeSet,
    .MasterPeriodSet                = &PWM_MasterPeriodSet,
    .MasterDutyCycleSet             = &PWM_MasterDutyCycleSet,
    .PeriodSet                      = &PWM_PeriodSet,
    .DutyCycleSet                   = &PWM_DutyCycleSet,
    .PhaseSelect                    = &PWM_PhaseSelect,
    .PhaseSet                       = &PWM_PhaseSet,
    .OverrideDataSet                = &PWM_OverrideDataSet,
    .OverrideDataHighSet            = &PWM_OverrideDataHighSet,
    .OverrideDataLowSet             = &PWM_OverrideDataLowSet,
    .OverrideDataGet                = &PWM_OverrideDataGet,
    .OverrideHighEnable             = &PWM_OverrideHighEnable,
    .OverrideLowEnable              = &PWM_OverrideLowEnable,
    .OverrideHighDisable            = &PWM_OverrideHighDisable,
    .OverrideLowDisable             = &PWM_OverrideLowDisable,
    .DeadTimeLowSet                 = &PWM_DeadTimeLowSet,
    .DeadTimeHighSet                = &PWM_DeadTimeHighSet,
    .DeadTimeSet                    = &PWM_DeadTimeSet,
    .TriggerCompareValueSet         = &PWM_TriggerCompareValueSet,
    .GeneratorInterruptEnable       = &PWM_GeneratorInterruptEnable,
    .GeneratorInterruptDisable      = &PWM_GeneratorInterruptDisable,
    .GeneratorEventStatusGet        = &PWM_GeneratorEventStatusGet,
    .GeneratorEventStatusClear      = &PWM_GeneratorEventStatusClear,

    .SpecialEventPrimaryCompareValueSet     = NULL,    
    .SpecialEventTriggerInterruptFlagClear  = NULL,
    .SpecialEventPrimaryInterruptEnable     = NULL,
    .SpecialEventPrimaryInterruptDisable    = NULL,
    .FaultModeLatchDisable                  = NULL,
    .FaultModeLatchEnable                   = NULL,
    .MasterPhaseSet                         = &PWM_MasterPhaseSet,
    .GeneratorDisable                       = &PWM_GeneratorDisable,
    .GeneratorEnable                        = &PWM_GeneratorEnable,
    .TriggerACompareValueSet                = &PWM_TriggerACompareValueSet,
    .TriggerBCompareValueSet                = &PWM_TriggerBCompareValueSet,
    .TriggerCCompareValueSet                = &PWM_TriggerCCompareValueSet,
    .TriggerDCompareValueSet                = &PWM_TriggerDCompareValueSet,
    .TriggerECompareValueSet                = &PWM_TriggerECompareValueSet,
    .TriggerFCompareValueSet                = &PWM_TriggerFCompareValueSet,
    .SoftwareUpdateRequest                  = &PWM_SoftwareUpdateRequest,
    .SoftwareUpdatePending                  = &PWM_SoftwareUpdatePending,
    .FaultModeLatchClear                    = &PWM_FaultModeLatchClear,
    .Trigger1Enable                         = &PWM_Trigger1Enable,
    .Trigger1Disable                        = &PWM_Trigger1Disable,
    .Trigger2Enable                         = &PWM_Trigger2Enable,
    .Trigger2Disable                        = &PWM_Trigger2Disable,
    .DACTriggerEnable                       = &PWM_DACTriggerEnable,
    .DACTriggerDisable                      = &PWM_DACTriggerDisable,
    .GeneratorEOCEventCallbackRegister = &PWM_GeneratorEOCEventCallbackRegister,
    
    .CommonEventCallbackRegister = &PWM_CommonEventCallbackRegister,
    
    .GeneratorTasks         = &PWM_GeneratorTasks,
    .CommonEventTasks       = &PWM_CommonEventTasks,
};

// Section: PWM Module APIs

void PWM_Initialize (void)
{
    /* dsPIC33AK512MC510: the configuration of the dsPIC33AK128MC106 build (MCC, mb_float.X) on the PWM register set of
       this device (PCI and IOCON / EVT registers split in two): PG1-PG3 center-aligned on the master period, PG2 / PG3
       started by PG1, complementary active-high outputs, fault PCI = comparator 3 output, latched.  The generators stay
       off here; the HAL sets period, dead time and ADC trigger and enables them (MCC_PWM_Enable). */
    /* ---- PG1: phase A ---- */
    PG1CON = 0x4000000CUL;        /* MODSEL center-aligned, CLKSEL master clock, MPERSEL (master period), self-trigger, ON = 0 */
    PG1STAT = 0x0UL;
    PG1IOCON1 = 0xCUL;         /* PENH, PENL, complementary, active-high */
    PG1IOCON2 = 0x800UL;       /* OSYNC: overrides as specified by UPDMOD; override / fault data 0 */
    PG1EVT1 = 0x3080000UL;     /* PGTRGSEL EOC, UPDTRG duty cycle, IEVTSEL none, ADC triggers off (HAL_PWM_SetADCTrigger) */
    PG1EVT2 = 0x0UL;
    PG1F1PCI1 = 0x3000000UL;   /* fault PCI: ACP latched, manual terminate (HAL_PWM_FaultClearBegin), not inverted */
    PG1F1PCI2 = 0x40000000UL;  /* fault PCI source: comparator 3 output (overcurrent window, cmp3.c) */
    PG1F2PCI1 = 0x0UL;
    PG1F2PCI2 = 0x0UL;
    PG1CLPCI1 = 0x0UL;
    PG1CLPCI2 = 0x0UL;
    PG1FFPCI1 = 0x0UL;
    PG1FFPCI2 = 0x0UL;
    PG1SPCI1 = 0x0UL;
    PG1SPCI2 = 0x0UL;
    PG1LEB = 0x0UL;
    PG1PHASE = 0x0UL;
    PG1DC = 0x0UL;
    PG1DCA = 0x0UL;
    PG1PER = 0x0UL;
    PG1DT = 0xA000AUL;
    PG1TRIGA = 0x0UL;
    PG1TRIGB = 0x0UL;
    PG1TRIGC = 0x0UL;
    PG1TRIGD = 0x0UL;
    PG1TRIGE = 0x0UL;
    PG1TRIGF = 0x0UL;
    PG1CAP = 0x0UL;
    /* ---- PG2: phase B ---- */
    PG2CON = 0x4001000CUL;        /* MODSEL center-aligned, CLKSEL master clock, MPERSEL (master period), start of cycle from the PG1 trigger output, ON = 0 */
    PG2STAT = 0x0UL;
    PG2IOCON1 = 0xCUL;         /* PENH, PENL, complementary, active-high */
    PG2IOCON2 = 0x800UL;       /* OSYNC: overrides as specified by UPDMOD; override / fault data 0 */
    PG2EVT1 = 0x3080000UL;     /* PGTRGSEL EOC, UPDTRG duty cycle, IEVTSEL none, ADC triggers off (HAL_PWM_SetADCTrigger) */
    PG2EVT2 = 0x0UL;
    PG2F1PCI1 = 0x3000000UL;   /* fault PCI: ACP latched, manual terminate (HAL_PWM_FaultClearBegin), not inverted */
    PG2F1PCI2 = 0x40000000UL;  /* fault PCI source: comparator 3 output (overcurrent window, cmp3.c) */
    PG2F2PCI1 = 0x0UL;
    PG2F2PCI2 = 0x0UL;
    PG2CLPCI1 = 0x0UL;
    PG2CLPCI2 = 0x0UL;
    PG2FFPCI1 = 0x0UL;
    PG2FFPCI2 = 0x0UL;
    PG2SPCI1 = 0x0UL;
    PG2SPCI2 = 0x0UL;
    PG2LEB = 0x0UL;
    PG2PHASE = 0x0UL;
    PG2DC = 0x0UL;
    PG2DCA = 0x0UL;
    PG2PER = 0x0UL;
    PG2DT = 0xA000AUL;
    PG2TRIGA = 0x0UL;
    PG2TRIGB = 0x0UL;
    PG2TRIGC = 0x0UL;
    PG2TRIGD = 0x0UL;
    PG2TRIGE = 0x0UL;
    PG2TRIGF = 0x0UL;
    PG2CAP = 0x0UL;
    /* ---- PG3: phase C ---- */
    PG3CON = 0x4001000CUL;        /* MODSEL center-aligned, CLKSEL master clock, MPERSEL (master period), start of cycle from the PG1 trigger output, ON = 0 */
    PG3STAT = 0x0UL;
    PG3IOCON1 = 0xCUL;         /* PENH, PENL, complementary, active-high */
    PG3IOCON2 = 0x800UL;       /* OSYNC: overrides as specified by UPDMOD; override / fault data 0 */
    PG3EVT1 = 0x3080000UL;     /* PGTRGSEL EOC, UPDTRG duty cycle, IEVTSEL none, ADC triggers off (HAL_PWM_SetADCTrigger) */
    PG3EVT2 = 0x0UL;
    PG3F1PCI1 = 0x3000000UL;   /* fault PCI: ACP latched, manual terminate (HAL_PWM_FaultClearBegin), not inverted */
    PG3F1PCI2 = 0x40000000UL;  /* fault PCI source: comparator 3 output (overcurrent window, cmp3.c) */
    PG3F2PCI1 = 0x0UL;
    PG3F2PCI2 = 0x0UL;
    PG3CLPCI1 = 0x0UL;
    PG3CLPCI2 = 0x0UL;
    PG3FFPCI1 = 0x0UL;
    PG3FFPCI2 = 0x0UL;
    PG3SPCI1 = 0x0UL;
    PG3SPCI2 = 0x0UL;
    PG3LEB = 0x0UL;
    PG3PHASE = 0x0UL;
    PG3DC = 0x0UL;
    PG3DCA = 0x0UL;
    PG3PER = 0x0UL;
    PG3DT = 0xA000AUL;
    PG3TRIGA = 0x0UL;
    PG3TRIGB = 0x0UL;
    PG3TRIGC = 0x0UL;
    PG3TRIGD = 0x0UL;
    PG3TRIGE = 0x0UL;
    PG3TRIGF = 0x0UL;
    PG3CAP = 0x0UL;
    CMBTRIG = 0x0UL;
    FSCL = 0x0UL;
    FSMINPER = 0x0UL;
    LFSR = 0x0UL;
    LOGCONA = 0x0UL;
    LOGCONB = 0x0UL;
    LOGCONC = 0x0UL;
    LOGCOND = 0x0UL;
    LOGCONE = 0x0UL;
    LOGCONF = 0x0UL;
    MDC = 0x0UL;
    MPER = 0x13870UL;            /* 79984 = 4999 counts << 4 (20 kHz center-aligned at 200 MHz / 2) */
    MPHASE = 0x0UL;
    PCLKCON = 0x1UL;             /* MCLKSEL clock generator 5 (200 MHz), DIVSEL 1:2 */
    PWMEVTA = 0x0UL;
    PWMEVTB = 0x0UL;
    PWMEVTC = 0x0UL;
    PWMEVTD = 0x0UL;
    PWMEVTE = 0x0UL;
    PWMEVTF = 0x0UL;

    PWM_GeneratorEOCEventCallbackRegister(&PWM_GeneratorEOCEventCallback);
    PWM_CommonEventCallbackRegister(&PWM_CommonEventCallback);
}

void PWM_Deinitialize (void)
{
    PWM_Disable();
    
    
    PG1CAP = 0x0UL;
    PG1CLPCI1 = 0x0UL;
    PG1CLPCI2 = 0x0UL;
    PG1CON = 0x0UL;
    PG1DC = 0x0UL;
    PG1DCA = 0x0UL;
    PG1DT = 0x0UL;
    PG1EVT1 = 0x0UL;
    PG1EVT2 = 0x0UL;
    PG1F1PCI1 = 0x0UL;
    PG1F1PCI2 = 0x0UL;
    PG1F2PCI1 = 0x0UL;
    PG1F2PCI2 = 0x0UL;
    PG1FFPCI1 = 0x0UL;
    PG1FFPCI2 = 0x0UL;
    PG1IOCON1 = 0x0UL;
    PG1IOCON2 = 0x0UL;
    PG1LEB = 0x0UL;
    PG1PER = 0x0UL;
    PG1PHASE = 0x0UL;
    PG1SPCI1 = 0x0UL;
    PG1SPCI2 = 0x0UL;
    PG1STAT = 0x0UL;
    PG1TRIGA = 0x0UL;
    PG1TRIGB = 0x0UL;
    PG1TRIGC = 0x0UL;
    PG1TRIGD = 0x0UL;
    PG1TRIGE = 0x0UL;
    PG1TRIGF = 0xFFFF0UL;
    PG2CAP = 0x0UL;
    PG2CLPCI1 = 0x0UL;
    PG2CLPCI2 = 0x0UL;
    PG2CON = 0x0UL;
    PG2DC = 0x0UL;
    PG2DCA = 0x0UL;
    PG2DT = 0x0UL;
    PG2EVT1 = 0x0UL;
    PG2EVT2 = 0x0UL;
    PG2F1PCI1 = 0x0UL;
    PG2F1PCI2 = 0x0UL;
    PG2F2PCI1 = 0x0UL;
    PG2F2PCI2 = 0x0UL;
    PG2FFPCI1 = 0x0UL;
    PG2FFPCI2 = 0x0UL;
    PG2IOCON1 = 0x0UL;
    PG2IOCON2 = 0x0UL;
    PG2LEB = 0x0UL;
    PG2PER = 0x0UL;
    PG2PHASE = 0x0UL;
    PG2SPCI1 = 0x0UL;
    PG2SPCI2 = 0x0UL;
    PG2STAT = 0x0UL;
    PG2TRIGA = 0x0UL;
    PG2TRIGB = 0x0UL;
    PG2TRIGC = 0x0UL;
    PG2TRIGD = 0x0UL;
    PG2TRIGE = 0x0UL;
    PG2TRIGF = 0xFFFF0UL;
    PG3CAP = 0x0UL;
    PG3CLPCI1 = 0x0UL;
    PG3CLPCI2 = 0x0UL;
    PG3CON = 0x0UL;
    PG3DC = 0x0UL;
    PG3DCA = 0x0UL;
    PG3DT = 0x0UL;
    PG3EVT1 = 0x0UL;
    PG3EVT2 = 0x0UL;
    PG3F1PCI1 = 0x0UL;
    PG3F1PCI2 = 0x0UL;
    PG3F2PCI1 = 0x0UL;
    PG3F2PCI2 = 0x0UL;
    PG3FFPCI1 = 0x0UL;
    PG3FFPCI2 = 0x0UL;
    PG3IOCON1 = 0x0UL;
    PG3IOCON2 = 0x0UL;
    PG3LEB = 0x0UL;
    PG3PER = 0x0UL;
    PG3PHASE = 0x0UL;
    PG3SPCI1 = 0x0UL;
    PG3SPCI2 = 0x0UL;
    PG3STAT = 0x0UL;
    PG3TRIGA = 0x0UL;
    PG3TRIGB = 0x0UL;
    PG3TRIGC = 0x0UL;
    PG3TRIGD = 0x0UL;
    PG3TRIGE = 0x0UL;
    PG3TRIGF = 0xFFFF0UL;
    CMBTRIG = 0x0UL;
    FSCL = 0x0UL;
    FSMINPER = 0x0UL;
    LFSR = 0x0UL;
    LOGCONA = 0x0UL;
    LOGCONB = 0x0UL;
    LOGCONC = 0x0UL;
    LOGCOND = 0x0UL;
    LOGCONE = 0x0UL;
    LOGCONF = 0x0UL;
    MDC = 0x0UL;
    MPER = 0x0UL;
    MPHASE = 0x0UL;
    PCLKCON = 0x0UL;
    PWMEVTA = 0x0UL;
    PWMEVTB = 0x0UL;
    PWMEVTC = 0x0UL;
    PWMEVTD = 0x0UL;
    PWMEVTE = 0x0UL;
    PWMEVTF = 0x0UL;
}

void PWM_GeneratorEOCEventCallbackRegister(void (*callback)(enum PWM_GENERATOR genNum))
{
    if(NULL != callback)
    {
        PWM_GeneratorEOCEventHandler = callback;
    }
}

void __attribute__ ((weak)) PWM_GeneratorEOCEventCallback ( enum PWM_GENERATOR genNum )
{ 
    (void)genNum;
} 

void PWM_CommonEventCallbackRegister(void (*callback)(enum PWM_COMMON_EVENT event))
{
    if(NULL != callback)
    {
        PWM_CommonEventHandler = callback;
    }
}

void __attribute__ ((weak)) PWM_CommonEventCallback ( enum PWM_COMMON_EVENT event )
{ 
    (void)event;
} 


void PWM_GeneratorTasks (enum PWM_GENERATOR intGen)
{
    switch(intGen)
    {
        case MOTOR1_PHASE_A:
            if(IFS1bits.PWM1IF == 1)
            {
                if(NULL != PWM_GeneratorEOCEventHandler)
                {
                    (*PWM_GeneratorEOCEventHandler)(intGen);
                }
                IFS1bits.PWM1IF = 0;
            }
            break;
        case MOTOR1_PHASE_B:
            if(IFS1bits.PWM2IF == 1)
            {
                if(NULL != PWM_GeneratorEOCEventHandler)
                {
                    (*PWM_GeneratorEOCEventHandler)(intGen);
                }
                IFS1bits.PWM2IF = 0;
            }
            break;
        case MOTOR1_PHASE_C:
            if(IFS1bits.PWM3IF == 1)
            {
                if(NULL != PWM_GeneratorEOCEventHandler)
                {
                    (*PWM_GeneratorEOCEventHandler)(intGen);
                }
                IFS1bits.PWM3IF = 0;
            }
            break;
        default:
            break;
    }
}

void PWM_CommonEventTasks(enum PWM_COMMON_EVENT event)
{
    switch(event)
    {
        case PWM_EVENT_A:
            if(IFS1bits.PEVTAIF == 1)
            {
                if(NULL != PWM_CommonEventHandler)
                {
                    (*PWM_CommonEventHandler)(event);
                }
            
                // clear the PWM PWM_EVENT_A interrupt flag
                IFS1bits.PEVTAIF = 0;
            }
            break;
        case PWM_EVENT_B:
            if(IFS1bits.PEVTBIF == 1)
            {
                if(NULL != PWM_CommonEventHandler)
                {
                    (*PWM_CommonEventHandler)(event);
                }
            
                // clear the PWM PWM_EVENT_B interrupt flag
                IFS1bits.PEVTBIF = 0;
            }
            break;
        case PWM_EVENT_C:
            if(IFS1bits.PEVTCIF == 1)
            {
                if(NULL != PWM_CommonEventHandler)
                {
                    (*PWM_CommonEventHandler)(event);
                }
            
                // clear the PWM PWM_EVENT_C interrupt flag
                IFS1bits.PEVTCIF = 0;
            }
            break;
        case PWM_EVENT_D:
            if(IFS1bits.PEVTDIF == 1)
            {
                if(NULL != PWM_CommonEventHandler)
                {
                    (*PWM_CommonEventHandler)(event);
                }
            
                // clear the PWM PWM_EVENT_D interrupt flag
                IFS1bits.PEVTDIF = 0;
            }
            break;
        case PWM_EVENT_E:
            if(IFS1bits.PEVTEIF == 1)
            {
                if(NULL != PWM_CommonEventHandler)
                {
                    (*PWM_CommonEventHandler)(event);
                }
            
                // clear the PWM PWM_EVENT_E interrupt flag
                IFS1bits.PEVTEIF = 0;
            }
            break;
        case PWM_EVENT_F:
            if(IFS1bits.PEVTFIF == 1)
            {
                if(NULL != PWM_CommonEventHandler)
                {
                    (*PWM_CommonEventHandler)(event);
                }
            
                // clear the PWM PWM_EVENT_F interrupt flag
                IFS1bits.PEVTFIF = 0;
            }
            break;
        default:
            break;
    }
}
/**
 End of File
*/
