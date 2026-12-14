/*
? [2025] Microchip Technology Inc. and its subsidiaries.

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
#include <stdio.h>
#include <string.h>

#include "pins.h"
#include "watchdog.h"
#include "pot.h"
#include "partition.h"
#include "../mdfu/boot_sequence.h"
#include "../mdfu/mdfu_config.h"
#include "../mdfu/mdfu_boot_demo.h"
#include "../mdfu/mdfu_partition_header.h"
#include "../mdfu/mdfu_partition_download.h"
#include "../mdfu/mdfu_partition_executable.h"

/* Scheduler includes. */
#include "FreeRTOS.h"
#include "task.h"
#include "queue.h"

#include "task_menu.h"

#define SCREEN_ROW_ACTIVE_FIRMWARE      6
#define SCREEN_ROW_BACKUP_FIRMWARE      11
#define SCREEN_ROW_POTENTIOMETER        15
#define SCREEN_ROW_UPDATE_NOTIFICATION  17

#define MENU_TASK_HIGH_RATE_BLOCK_MS ( 50U )

static QueueHandle_t bootEventQueue = NULL;

static inline void ClearScreen(void)
{
    (void)printf("\033" "[2J");  //clear screen
}

static void CursorRowSet(int row)
{    
    (void)printf("\033" "[%d;0f", row);
}

static void CursorHide(void)
{
    (void)printf("\033" "[?25l");
}

static void RowClear(int row){
    CursorRowSet(row);
    (void)printf("                                                                            \r\n");
}

static void VersionInfoClear(int row)
{
    //Clear the existing information
    RowClear(row);
    RowClear(row+1);
    RowClear(row+2);
    
    CursorRowSet(row);
}

static void FirmwareUpdateVersionInfo(void)
{
    VersionInfoClear(SCREEN_ROW_BACKUP_FIRMWARE);
    
    (void)printf("  Partition: %i\r\n", PARTITION_InactiveGet());
    (void)printf("  Anti-rollback Monotonic Counter: (Firmware update in-progress)\r\n");
    (void)printf("  Version: (Firmware update in-progress)\r\n");
}

static void VersionInfoPrint(int row, const struct MDFU_PARTITION * partition)
{
    size_t amountRead = 0;
    uint8_t versionBuffer[MDFU_PARTITION_HEADER_VERSION_NUMBER_LENGTH];
    uint32_t antirollbackCounter;
    
    VersionInfoClear(row);
        
    (void)printf("  Partition: %i\r\n", (partition == &executable) ? PARTITION_ActiveGet() : PARTITION_InactiveGet());

    amountRead = MDFU_HeaderItemBufferRead(partition, MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER, MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER_LENGTH, &antirollbackCounter);
    
    if(amountRead == MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER_LENGTH){
        (void)printf("  Anti-rollback Monotonic Counter: %lu\r\n", 
                antirollbackCounter
        );
    } else {
        (void)printf("  Anti-rollback Monotonic Counter: Missing/Invalid\r\n");
    }
    
    amountRead = MDFU_HeaderItemBufferRead(partition, MDFU_PARTITION_HEADER_VERSION_NUMBER, MDFU_PARTITION_HEADER_VERSION_NUMBER_LENGTH, versionBuffer);
    
    if(amountRead == MDFU_PARTITION_HEADER_VERSION_NUMBER_LENGTH){        
        (void)printf("  Version: %u.%u.%u\r\n", versionBuffer[2], versionBuffer[1], versionBuffer[0]);
    } else {
        (void)printf("  Version: Missing/Invalid\r\n");
    }
    
    (void)printf("\r\n");    
}

static void PrintHeader(void)
{
    ClearScreen();
    CursorRowSet(0);
    CursorHide();
    
    (void)printf("******************************************************\r\n");
    (void)printf(" dsPIC33AK512MPS512 Live-Download Dual-Partition demo \r\n");
    (void)printf("******************************************************\r\n");
    (void)printf("\r\n");
       
    //Print active partition information
    (void)printf("Active Firmware:\r\n");
    VersionInfoPrint(SCREEN_ROW_ACTIVE_FIRMWARE, &executable);   
           
    //Print inactive partition information
    (void)printf("Backup Firmware:\r\n");
    VersionInfoPrint(SCREEN_ROW_BACKUP_FIRMWARE, &download);   
    
    (void)printf("\r\n");
}

static void PrintADC(void)
{
    uint16_t potentiometerReading = pot.read();

    CursorRowSet(SCREEN_ROW_POTENTIOMETER);
    (void)printf("Potentiometer: 0x%04X\r\n", potentiometerReading);
}

/**
 * @brief Receives events from the MDFU bootloader regarding live-download 
 * status changes.
 * 
 * @param newEvent - event that just happened
 */
void TASK_MENU_EventFromBoot(enum MDFU_BOOT_EVENT newEvent)
{
    if(bootEventQueue != NULL)
    {
        (void)xQueueOverwrite(bootEventQueue, &newEvent);
    }
}

static void StatusUpdate(const char *update)
{
    //Clear the status first
    RowClear(SCREEN_ROW_UPDATE_NOTIFICATION);
    
    if(update != NULL){
        CursorRowSet(SCREEN_ROW_UPDATE_NOTIFICATION);
        (void)printf("  ** %s **\r\n", update);
    }
}

static void BootStatusUpdate(void)
{
    enum MDFU_BOOT_EVENT event;

    if(xQueueReceive(bootEventQueue, &event, 0) == pdTRUE)
    {
        switch(event)
        {
            case MDFU_BOOT_EVENT_DOWNLOAD_IN_PROGRESS:
                FirmwareUpdateVersionInfo();
                StatusUpdate("Firmware update in-progress.");
                break;

            case MDFU_BOOT_EVENT_DOWNLOAD_COMPLETE:
                VersionInfoPrint(SCREEN_ROW_BACKUP_FIRMWARE, &download);   
                StatusUpdate("Firmware update available. Reset the device to run the new firmware.");
                break;

            case MDFU_BOOT_EVENT_DOWNLOAD_FAILED:
                VersionInfoPrint(SCREEN_ROW_BACKUP_FIRMWARE, &download);   
                StatusUpdate("Firmware update rejected.");
                break;

            default:
                break;               
        }
    }
}

void TASK_MENU_Run(void *pvParameters)
{
    (void)pvParameters;

    bootEventQueue = xQueueCreate(1U, sizeof(enum MDFU_BOOT_EVENT));

    pot.initialize();

    PrintHeader();

    while(1)
    {
        TickType_t xBlockTime = pdMS_TO_TICKS(MENU_TASK_HIGH_RATE_BLOCK_MS);

        (void)ulTaskNotifyTake(pdTRUE, xBlockTime);

        WATCHDOG_TimerClear();
        
        BootStatusUpdate();
        
        //Always print the ADC value.
        PrintADC();
    }
}
