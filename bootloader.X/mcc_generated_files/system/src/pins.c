/**
 * PINS Generated Driver Source File 
 * 
 * @file      pins.c
 *            
 * @ingroup   pinsdriver
 *            
 * @brief     This is the generated driver source file for PINS driver.
 *
 * @skipline @version   PLIB Version 1.0.2
 *
 * @skipline  Device : dsPIC33AK128MC106
*/

/*
© [2025] Microchip Technology Inc. and its subsidiaries.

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

// Section: Includes
#include <xc.h>
#include <stddef.h>
#include "../pins.h"

// Section: File specific functions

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

// Section: Driver Interface Function Definitions
void PINS_Initialize(void)
{
    /* dsPIC33AK512MC510 DIM (EV67N21A) on the MCLV-48V-300W: the pin state of the application while the boot loader
       runs - PWM pins RD0-RD3, RC3/RC4 low outputs (gates off), LED1 RE2 on, UART1 U1TX RC15/RP48 (idle high),
       U1RX RC14/RP47 (PKoB virtual COM port) */
    LATA = 0x0000UL;
    LATB = 0x0000UL;
    LATC = 0x8000UL;          /* RC15 = U1TX idle high */
    LATD = 0x0000UL;
    LATE = 0x0004UL;          /* RE2 = LED1: on while the boot loader runs */
    LATF = 0x0000UL;
    LATG = 0x0000UL;

    TRISA = 0xFFFFUL;
    TRISB = 0xFFFFUL;
    TRISC = 0x7FE6UL;
    TRISD = 0xFFF0UL;
    TRISE = 0x0013UL;
    TRISF = 0x000FUL;
    TRISG = 0x0007UL;

    CNPUA = 0x0000UL;
    CNPUB = 0x0000UL;
    CNPUC = 0x0000UL;
    CNPUD = 0x0000UL;
    CNPUE = 0x0000UL;
    CNPUF = 0x0000UL;
    CNPUG = 0x0000UL;
    CNPDA = 0x0000UL;
    CNPDB = 0x0000UL;
    CNPDC = 0x0000UL;
    CNPDD = 0x0000UL;
    CNPDE = 0x0000UL;
    CNPDF = 0x0000UL;
    CNPDG = 0x0000UL;

    ODCA = 0x0000UL;
    ODCB = 0x0000UL;
    ODCC = 0x0000UL;
    ODCD = 0x0000UL;
    ODCE = 0x0000UL;
    ODCF = 0x0000UL;
    ODCG = 0x0000UL;

    ANSELA = 0xEFFFUL;
    ANSELB = 0xFFFFUL;
    ANSELC = 0x3FE6UL;
    ANSELD = 0x8F80UL;
    ANSELE = 0x0001UL;
    ANSELF = 0x0001UL;

    PINS_PPSUnlock();
        RPINR13bits.U1RXR = 0x002FUL;     /* RC14 (RP47) -> U1RX */
        RPOR11bits.RP48R = 0x0013UL;      /* RC15 (RP48) <- U1TX */
    PINS_PPSLock();
}

