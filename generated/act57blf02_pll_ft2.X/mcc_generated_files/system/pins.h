/**
 * PINS Generated Driver Header File 
 * 
 * @file      pins.h
 *            
 * @defgroup  pinsdriver Pins Driver
 *            
 * @brief     The Pin Driver directs the operation and function of 
 *            the selected device pins using dsPIC MCUs.
 *
 * @skipline @version   PLIB Version 1.0.5
 *
 * @skipline  Device : dsPIC33AK128MC106
*/

/*
© [2026] Microchip Technology Inc. and its subsidiaries.

    Subject to your compliance with these terms, you may use Microchip 
    software and any derivatives exclusively with Microchip products. 
    You are responsible for complying with 3rd party license terms  
    applicable to your use of 3rd party software (including open source  
    software) that may accompany Microchip software. SOFTWARE IS ?AS IS.? 
    NO WARRANTIES, WHETHER EXPRESS, IMPLIED OR STATUTORY, APPLY TO THIS 
    SOFTWARE, INCLUDING ANY IMPLIED WARRANTIES OF NON-INFRINGEMENT,  
    MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE. IN NO EVENT 
    WILL MICROCHIP BE LIABLE FOR ANY INDIRECT, SPECIAL, PUNITIVE, 
    INCIDENTAL OR CONSEQUENTIAL LOSS, DAMAGE, COST OR EXPENSE OF ANY 
    KIND WHATSOEVER RELATED TO THE SOFTWARE, HOWEVER CAUSED, EVEN IF 
    MICROCHIP HAS BEEN ADVISED OF THE POSSIBILITY OR THE DAMAGES ARE 
    FORESEEABLE. TO THE FULLEST EXTENT ALLOWED BY LAW, MICROCHIP?S 
    TOTAL LIABILITY ON ALL CLAIMS RELATED TO THE SOFTWARE WILL NOT 
    EXCEED AMOUNT OF FEES, IF ANY, YOU PAID DIRECTLY TO MICROCHIP FOR 
    THIS SOFTWARE.
*/

#ifndef PINS_H
#define PINS_H
// Section: Includes
#include <xc.h>

/**
 * @ingroup  pinsdriver
 * @brief    Locks all the Peripheral Remapping registers and cannot be written.
 * @return   none  
 */
#define PINS_PPSLock()           (RPCONbits.IOLOCK = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Unlocks all the Peripheral Remapping registers and can be written.
 * @return   none  
 */
#define PINS_PPSUnlock()         (RPCONbits.IOLOCK = 0)

// Section: Device Pin Macros
/**
 * @ingroup  pinsdriver
 * @brief    Sets the RC0 GPIO Pin which has a custom name of MCAF_TESTPOINT1 to High
 * @pre      The RC0 must be set as Output Pin             
 * @param    none
 * @return   none  
 */
#define MCAF_TESTPOINT1_SetHigh()          (_LATC0 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Sets the RC0 GPIO Pin which has a custom name of MCAF_TESTPOINT1 to Low
 * @pre      The RC0 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_TESTPOINT1_SetLow()           (_LATC0 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Toggles the RC0 GPIO Pin which has a custom name of MCAF_TESTPOINT1
 * @pre      The RC0 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_TESTPOINT1_Toggle()           (_LATC0 ^= 1)

/**
 * @ingroup  pinsdriver
 * @brief    Reads the value of the RC0 GPIO Pin which has a custom name of MCAF_TESTPOINT1
 * @param    none
 * @return   none  
 */
#define MCAF_TESTPOINT1_GetValue()         _RC0

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RC0 GPIO Pin which has a custom name of MCAF_TESTPOINT1 as Input
 * @param    none
 * @return   none  
 */
#define MCAF_TESTPOINT1_SetDigitalInput()  (_TRISC0 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RC0 GPIO Pin which has a custom name of MCAF_TESTPOINT1 as Output
 * @param    none
 * @return   none  
 */
#define MCAF_TESTPOINT1_SetDigitalOutput() (_TRISC0 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Sets the RE3 GPIO Pin which has a custom name of MCAF_LED2 to High
 * @pre      The RE3 must be set as Output Pin             
 * @param    none
 * @return   none  
 */
#define MCAF_LED2_SetHigh()          (_LATE3 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Sets the RE3 GPIO Pin which has a custom name of MCAF_LED2 to Low
 * @pre      The RE3 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_LED2_SetLow()           (_LATE3 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Toggles the RE3 GPIO Pin which has a custom name of MCAF_LED2
 * @pre      The RE3 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_LED2_Toggle()           (_LATE3 ^= 1)

/**
 * @ingroup  pinsdriver
 * @brief    Reads the value of the RE3 GPIO Pin which has a custom name of MCAF_LED2
 * @param    none
 * @return   none  
 */
#define MCAF_LED2_GetValue()         _RE3

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RE3 GPIO Pin which has a custom name of MCAF_LED2 as Input
 * @param    none
 * @return   none  
 */
#define MCAF_LED2_SetDigitalInput()  (_TRISE3 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RE3 GPIO Pin which has a custom name of MCAF_LED2 as Output
 * @param    none
 * @return   none  
 */
#define MCAF_LED2_SetDigitalOutput() (_TRISE3 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Sets the RE2 GPIO Pin which has a custom name of MCAF_LED1 to High
 * @pre      The RE2 must be set as Output Pin             
 * @param    none
 * @return   none  
 */
#define MCAF_LED1_SetHigh()          (_LATE2 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Sets the RE2 GPIO Pin which has a custom name of MCAF_LED1 to Low
 * @pre      The RE2 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_LED1_SetLow()           (_LATE2 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Toggles the RE2 GPIO Pin which has a custom name of MCAF_LED1
 * @pre      The RE2 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_LED1_Toggle()           (_LATE2 ^= 1)

/**
 * @ingroup  pinsdriver
 * @brief    Reads the value of the RE2 GPIO Pin which has a custom name of MCAF_LED1
 * @param    none
 * @return   none  
 */
#define MCAF_LED1_GetValue()         _RE2

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RE2 GPIO Pin which has a custom name of MCAF_LED1 as Input
 * @param    none
 * @return   none  
 */
#define MCAF_LED1_SetDigitalInput()  (_TRISE2 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RE2 GPIO Pin which has a custom name of MCAF_LED1 as Output
 * @param    none
 * @return   none  
 */
#define MCAF_LED1_SetDigitalOutput() (_TRISE2 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Sets the RA12 GPIO Pin which has a custom name of MCAF_BUTTON1 to High
 * @pre      The RA12 must be set as Output Pin             
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON1_SetHigh()          (_LATA12 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Sets the RA12 GPIO Pin which has a custom name of MCAF_BUTTON1 to Low
 * @pre      The RA12 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON1_SetLow()           (_LATA12 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Toggles the RA12 GPIO Pin which has a custom name of MCAF_BUTTON1
 * @pre      The RA12 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON1_Toggle()           (_LATA12 ^= 1)

/**
 * @ingroup  pinsdriver
 * @brief    Reads the value of the RA12 GPIO Pin which has a custom name of MCAF_BUTTON1
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON1_GetValue()         _RA12

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RA12 GPIO Pin which has a custom name of MCAF_BUTTON1 as Input
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON1_SetDigitalInput()  (_TRISA12 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RA12 GPIO Pin which has a custom name of MCAF_BUTTON1 as Output
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON1_SetDigitalOutput() (_TRISA12 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Sets the RE1 GPIO Pin which has a custom name of MCAF_BUTTON2 to High
 * @pre      The RE1 must be set as Output Pin             
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON2_SetHigh()          (_LATE1 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Sets the RE1 GPIO Pin which has a custom name of MCAF_BUTTON2 to Low
 * @pre      The RE1 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON2_SetLow()           (_LATE1 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Toggles the RE1 GPIO Pin which has a custom name of MCAF_BUTTON2
 * @pre      The RE1 must be set as Output Pin
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON2_Toggle()           (_LATE1 ^= 1)

/**
 * @ingroup  pinsdriver
 * @brief    Reads the value of the RE1 GPIO Pin which has a custom name of MCAF_BUTTON2
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON2_GetValue()         _RE1

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RE1 GPIO Pin which has a custom name of MCAF_BUTTON2 as Input
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON2_SetDigitalInput()  (_TRISE1 = 1)

/**
 * @ingroup  pinsdriver
 * @brief    Configures the RE1 GPIO Pin which has a custom name of MCAF_BUTTON2 as Output
 * @param    none
 * @return   none  
 */
#define MCAF_BUTTON2_SetDigitalOutput() (_TRISE1 = 0)

/**
 * @ingroup  pinsdriver
 * @brief    Initializes the PINS module
 * @param    none
 * @return   none  
 */
void PINS_Initialize(void);



/* Hall inputs read by mcf.c (dsPIC33AK512MC510 DIM: MCLV Hall connector J5 = M1_HALL_A/B/C on RD4/RD5/RD6) */
#define MCF_HALL_PORT   PORTD
#define MCF_HALL_PIN_A  4u
#define MCF_HALL_PIN_B  5u
#define MCF_HALL_PIN_C  6u

#endif
