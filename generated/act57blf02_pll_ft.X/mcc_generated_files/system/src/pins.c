/**
 * PINS Generated Driver Source File 
 * 
 * @file      pins.c
 *            
 * @ingroup   pinsdriver
 *            
 * @brief     This is the generated driver source file for PINS driver.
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

// Section: Includes
#include <xc.h>
#include <stddef.h>
#include "../pins.h"

// Section: File specific functions

// Section: Driver Interface Function Definitions
void PINS_Initialize(void)
{
    /* dsPIC33AK512MC510 DIM (EV67N21A) on the MCLV-48V-300W - same functions as the dsPIC33AK128MC106 build:
       PWM1H/L RD2/RD3, PWM2H/L RD0/RD1, PWM3H/L RC3/RC4 (outputs, low)
       LED1 RE2, LED2 RE3 (outputs), BUTTON1 RA12, BUTTON2 RE1 (digital inputs)
       TESTPOINT1 RC0 (DIM test point TP2; RA1 is the PKoB clock PGC2 on this DIM and stays untouched)
       UART1 (X2Cscope, PKoB virtual COM port): U1TX RC15/RP48 (idle high), U1RX RC14/RP47
       QEI1 (J7): A RD14/RP63, B RD13/RP62, index RD12/RP61; Hall (J5): RD4/RD5/RD6 (digital inputs)
       analog: OA1 RA2-RA4, OA2 RB0-RB2, OA3 RA5/RA6/RB5, VA RA9, VB RA10, VC RB8, TEMP RB9, IC_EXT RB13,
       POT RB15, VBUS RF0 */
    LATA = 0x0000UL;
    LATB = 0x0000UL;
    LATC = 0x8000UL;          /* RC15 = U1TX idle high */
    LATD = 0x0000UL;
    LATE = 0x0000UL;
    LATF = 0x0000UL;
    LATG = 0x0000UL;

    TRISA = 0xFFFFUL;
    TRISB = 0xFFFFUL;
    TRISC = 0x7FE6UL;         /* outputs: RC0 test point, RC3/RC4 PWM3, RC15 U1TX */
    TRISD = 0xFFF0UL;         /* outputs: RD0-RD3 PWM1/PWM2 */
    TRISE = 0x0013UL;         /* outputs: RE2 LED1, RE3 LED2 */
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

    ANSELA = 0xEFFFUL;        /* RA12 (BUTTON1) digital */
    ANSELB = 0xFFFFUL;
    ANSELC = 0x3FE6UL;        /* RC0, RC3, RC4, RC14, RC15 digital */
    ANSELD = 0x8F80UL;        /* RD12-RD14 (QEI) and RD0-RD6 digital */
    ANSELE = 0x0001UL;
    ANSELF = 0x0001UL;        /* RF0 = VBUS analog */

    PINS_PPSUnlock();
        RPINR9bits.QEIINDX1R = 0x003DUL;  /* RD12 (RP61) -> QEI1 index */
        RPINR9bits.QEIA1R = 0x003FUL;     /* RD14 (RP63) -> QEI1 A */
        RPINR9bits.QEIB1R = 0x003EUL;     /* RD13 (RP62) -> QEI1 B */
        RPINR13bits.U1RXR = 0x002FUL;     /* RC14 (RP47) -> U1RX */
        RPOR11bits.RP48R = 0x0013UL;      /* RC15 (RP48) <- U1TX */
    PINS_PPSLock();
}

