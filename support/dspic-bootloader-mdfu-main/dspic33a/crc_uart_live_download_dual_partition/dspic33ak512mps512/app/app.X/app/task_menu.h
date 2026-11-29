/*
    Copyright (C) [2026] Microchip Technology Inc. and its subsidiaries.

    Subject to your compliance with these terms, you may use Microchip 
    software and any derivatives exclusively with Microchip products. 
    You are responsible for complying with 3rd party license terms  
    applicable to your use of 3rd party software (including open source  
    software) that may accompany Microchip software. SOFTWARE IS "AS IS." 
    NO WARRANTIES, WHETHER EXPRESS, IMPLIED OR STATUTORY, APPLY TO THIS 
    SOFTWARE, INCLUDING ANY IMPLIED WARRANTIES OF NON-INFRINGEMENT,  
    MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE. IN NO EVENT 
    WILL MICROCHIP BE LIABLE FOR ANY INDIRECT, SPECIAL, PUNITIVE, 
    INCIDENTAL OR CONSEQUENTIAL LOSS, DAMAGE, COST OR EXPENSE OF ANY 
    KIND WHATSOEVER RELATED TO THE SOFTWARE, HOWEVER CAUSED, EVEN IF 
    MICROCHIP HAS BEEN ADVISED OF THE POSSIBILITY OR THE DAMAGES ARE 
    FORESEEABLE. TO THE FULLEST EXTENT ALLOWED BY LAW, MICROCHIP'S 
    TOTAL LIABILITY ON ALL CLAIMS RELATED TO THE SOFTWARE WILL NOT 
    EXCEED AMOUNT OF FEES, IF ANY, YOU PAID DIRECTLY TO MICROCHIP FOR 
    THIS SOFTWARE.
*/


#ifndef TASK_MENU_H
#define	TASK_MENU_H

#ifdef	__cplusplus
extern "C" {
#endif

#include "mdfu_boot_event.h"

/**
 * @brief    Menu and console task. Refreshes the header, menu and potentiometer
 *           reading, and processes UART commands. Intended to be created with
 *           xTaskCreate().
 * @param[in] pvParameters - unused FreeRTOS task parameter
 * @return   none (does not return)
 */
void TASK_MENU_Run(void *pvParameters);

/**
 * @brief    Requests that the menu task refresh (reprint) the potentiometer
 *           reading. Called by the potentiometer task on its periodic tick.
 *           Signals the menu task through a FreeRTOS task notification; has no
 *           effect until the menu task has started.
 * @param    none
 * @return   none
 */
void TASK_MENU_RequestPotRefresh(void);

/**
 * @brief      Application-implemented callback invoked whenever a
 *             boot/update event occurs. This is the default target of
 *             MDFU_BOOT_EVENT_CALLBACK.
 * @param[in]  event - the event that occurred.
 */
void BOOT_EventCallback(enum MDFU_BOOT_EVENT event);

#ifdef	__cplusplus
}
#endif

#endif	/* TASK_MENU_H */
