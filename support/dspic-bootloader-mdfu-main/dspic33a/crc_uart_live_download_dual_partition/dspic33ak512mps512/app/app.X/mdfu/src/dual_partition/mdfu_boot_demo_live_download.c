/*
Copyright (c) [2012-2024] Microchip Technology Inc.  

    All rights reserved.

    You are permitted to use the accompanying software and its derivatives 
    with Microchip products. See the Microchip license agreement accompanying 
    this software, if any, for additional info regarding your rights and 
    obligations.
    
    MICROCHIP SOFTWARE AND DOCUMENTATION ARE PROVIDED "AS IS" WITHOUT 
    WARRANTY OF ANY KIND, EITHER EXPRESS OR IMPLIED, INCLUDING WITHOUT 
    LIMITATION, ANY WARRANTY OF MERCHANTABILITY, TITLE, NON-INFRINGEMENT 
    AND FITNESS FOR A PARTICULAR PURPOSE. IN NO EVENT WILL MICROCHIP OR ITS
    LICENSORS BE LIABLE OR OBLIGATED UNDER CONTRACT, NEGLIGENCE, STRICT 
    LIABILITY, CONTRIBUTION, BREACH OF WARRANTY, OR OTHER LEGAL EQUITABLE 
    THEORY FOR ANY DIRECT OR INDIRECT DAMAGES OR EXPENSES INCLUDING BUT NOT 
    LIMITED TO ANY INCIDENTAL, SPECIAL, INDIRECT OR CONSEQUENTIAL DAMAGES, 
    OR OTHER SIMILAR COSTS. 
    
    To the fullest extend allowed by law, Microchip and its licensors 
    liability will not exceed the amount of fees, if any, that you paid 
    directly to Microchip to use this software. 
    
    THIRD PARTY SOFTWARE:  Notwithstanding anything to the contrary, any 
    third party software accompanying this software is subject to the terms 
    and conditions of the third party's license agreement.  To the extent 
    required by third party licenses covering such third party software, 
    the terms of such license will apply in lieu of the terms provided in 
    this notice or applicable license.  To the extent the terms of such 
    third party licenses prohibit any of the restrictions described here, 
    such restrictions will not apply to such third party software.
*/

#include <stdbool.h>
#include <stdint.h>
#include "mdfu_boot_demo.h"
#include "mdfu_verification.h"
#include "mdfu_command_processor.h"
#include "mdfu_partition.h"
#include "mdfu_partition_header.h"
#include "mdfu_partition_executable.h"
#include "mdfu_partition_download.h"
#include "mdfu_boot_event.h"
#include "partition.h"

/* Macro invoked to report a boot/update event (enum
 * MDFU_BOOT_EVENT above), so this module stays unaware of how, or whether,
 * the event is handled.
 *
 * Defaults to a no-op. To receive events, define this macro in the
 * project's mdfu_config.h to call an application-provided function, e.g.:
 *     #define MDFU_BOOT_EVENT_CALLBACK(event) BOOT_EventCallback(event)
 *
 * Example handler implementation:
 *     void BOOT_EventCallback(enum MDFU_BOOT_EVENT event)
 *     {
 *         switch (event)
 *         {
 *             case MDFU_BOOT_EVENT_DOWNLOAD_COMPLETE:
 *                 // handle event
 *                 break;
 *             default:
 *                 break;
 *         }
 *     }
 */
#ifndef MDFU_BOOT_EVENT_CALLBACK
#define MDFU_BOOT_EVENT_CALLBACK(event) ((void)(event))
#else
extern void MDFU_BOOT_EVENT_CALLBACK(enum MDFU_BOOT_EVENT event);
#endif

#define MAXIMUM_COUNTER_VALUE (0xFFFUL)
static enum MDFU_COMMAND_RESULT lastCommandResult = MDFU_COMMAND_SESSION_WAITING;

void MDFU_BootDemoInitialize(void)
{
    lastCommandResult = MDFU_COMMAND_SESSION_WAITING;

    MDFU_CommandInitialize();
}

void MDFU_BootDemoTasks(void)
{
    enum MDFU_COMMAND_RESULT commandResult = MDFU_CommandProcess();

    if (commandResult != lastCommandResult)
    {
        switch (commandResult)
        {
            case MDFU_COMMAND_SESSION_IN_PROGRESS:
                MDFU_BOOT_EVENT_CALLBACK(MDFU_BOOT_EVENT_DOWNLOAD_IN_PROGRESS);
                break;

            case MDFU_COMMAND_SESSION_COMPLETE:
                MDFU_BOOT_EVENT_CALLBACK(MDFU_BOOT_EVENT_DOWNLOAD_COMPLETE);
                break;

            case MDFU_COMMAND_SESSION_FAILED:
                MDFU_BOOT_EVENT_CALLBACK(MDFU_BOOT_EVENT_DOWNLOAD_FAILED);
                break;

            default:
                break;
        }
    }

    lastCommandResult = commandResult;
}

/**
 * @brief Check if the anti-rollback counter is a valid value
 * @param counter The anti-rollback counter
 * @return True if valid, false if invalid
 */
static bool IsAntirollbackCounterValid(uint32_t counter)
{
    return (counter > 0) && (counter <= MAXIMUM_COUNTER_VALUE);
}

/**
 * @brief Check if the download partition's counter should be preferred over
 *        the executable partition's at the next reset
 * @param downloadCounter The download partition's anti-rollback counter
 * @param executableCounter The executable partition's anti-rollback counter
 * @return True if the download counter is greater, or tied and the download
 *         partition would win the hardware tie-break
 */
static bool IsDownloadCounterNewer(uint32_t downloadCounter, uint32_t executableCounter)
{
    bool isGreater = (downloadCounter > executableCounter);
    bool isTiedInDownloadsFavor = (downloadCounter == executableCounter) &&
                                   (PARTITION_ActiveGet() == 2);

    return isGreater || isTiedInDownloadsFavor;
}

bool MDFU_BootIsInstallationAllowed(void)
{
    bool updatePending = false;

    /* Default to the lowest possible version in case either version number is
     * unable to be read.
     */
    uint32_t downloadAntirollbackMonotonicCounter = 0U;
    uint32_t executableAntirollbackMonotonicCounter = 0U;

    (void)MDFU_HeaderItemBufferRead(&download,
                                     MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER,
                                     sizeof(uint32_t), &downloadAntirollbackMonotonicCounter);
    (void)MDFU_HeaderItemBufferRead(&executable,
                                     MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER,
                                     sizeof(uint32_t), &executableAntirollbackMonotonicCounter);

    /* The new image will be installed/run if its counter is in a valid
     * range and it is newer than the executable partition's counter (see
     * IsAntirollbackCounterValid() and IsDownloadCounterNewer()).
     */
    if (IsAntirollbackCounterValid(downloadAntirollbackMonotonicCounter) &&
        IsDownloadCounterNewer(downloadAntirollbackMonotonicCounter,
                                executableAntirollbackMonotonicCounter))
    {
        if (MDFU_Verify(&download) == MDFU_VERIFY_CODE_SUCCESS)
        {
            updatePending = true;
        }
    }

    return updatePending;
}
