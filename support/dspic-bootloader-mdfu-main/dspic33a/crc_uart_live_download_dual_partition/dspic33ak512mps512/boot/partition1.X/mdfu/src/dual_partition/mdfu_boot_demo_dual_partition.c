/*
Copyright (c) [2012-2026] Microchip Technology Inc.  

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
#include <string.h>
#include <xc.h>
#include "ram_execution.h"
#include "mdfu_boot_demo.h"
#include "mdfu_verification.h"
#include "mdfu_command_processor.h"
#include "mdfu_partition.h"
#include "mdfu_partition_header.h"
#include "mdfu_recovery_authorization.h"
#include "mdfu_partition_executable.h"
#include "mdfu_partition_download.h"
#include "mdfu_partition_boot.h"
#include "flash.h"
#include "flash_types.h"
#include "boot_sequence.h"
#include "mdfu_reset.h"
#include "mdfu_config.h"
#include "critical_region.h"
#include "flash_region.h"
#include "s3.h"
#include "led0.h"

#include "irt.h"
#include "partition.h"

#if (MDFU_BOOT_ENTRY_KEY == 0)
    #error "0 is an invalid boot entry key value."
#endif

static enum MDFU_COMMAND_RESULT status = MDFU_COMMAND_SESSION_WAITING;

static struct MDFU_PARTITION const * partitionToRecover = NULL;

#ifdef __XC__
static uint32_t bootEntryKey __attribute__((persistent, address(MDFU_BOOT_ENTRY_KEY_ADDRESS)));
#endif

extern const struct FLASH_REGION flashRegion1;
extern const struct FLASH_REGION flashRegion2;

#ifndef INACTIVE_BTSEQ_MEMORY
#define INACTIVE_BTSEQ_MEMORY ((const flash_data_t *)MDFU_CONFIG_INACTIVE_BTSEQ_ADDRESS)
#endif

#ifndef ACTIVE_BTSEQ_MEMORY
#define ACTIVE_BTSEQ_MEMORY ((const flash_data_t *)MDFU_CONFIG_ACTIVE_BTSEQ_ADDRESS)
#endif

/* The hardware boot sequence field is a 12-bit value. A lower boot sequence
 * number takes higher boot priority, and the all-ones value (0xFFF) is
 * reserved as invalid (see BSEQ_StatusGet()). The anti-rollback monotonic
 * counter is mapped into this space, inverted, so that a larger counter
 * always produces a lower (higher-priority) boot sequence number, and so
 * that the reserved 0xFFF value is never produced.
 */
#define COUNTER_VALUE_MAXIMUM   (0xFFFUL)
#define COUNTER_VALUE_MASK      (0xFFFUL)

enum BOOT_STATE {
    BOOT_STATE_RESET,
    BOOT_STATE_BOOTING,
    BOOT_STATE_FIRMWARE_UPDATE_MODE,
    BOOT_STATE_RECOVERY
};

static enum BOOT_STATE state = BOOT_STATE_RESET;

/*******************************************************************************
 * Private Functions
 ******************************************************************************/
static uint32_t const * BtseqAddressGet(struct MDFU_PARTITION const * const partition);
static bool Activate(struct MDFU_PARTITION const * partition);
static bool ActivationIsCorrupted(struct MDFU_PARTITION const * const partition);
static bool ActivationIsValid(struct MDFU_PARTITION const * const partition);
static bool Deactivate(struct MDFU_PARTITION const * const partition);
static bool InactiveDeactivateOnMatching(void);

static void StateReset(void);
static void StateBooting(void);
static void StateFirmwareUpdateEnter(void);
static void StateFirmwareUpdate(void);
static void StateRecovery(void);

static bool UserRequestedFirmwareUpdate(void);
static void PeripheralDeinitialize(void);
static void ExecutableLaunch(void);
static void RAMExecutionDisable(void);
static bool BootEntryIsRequested(void);
static void BootEntryRequestClear(void);
static void PartitionTargetsSet(void);

static void AntirollbackCounterToBootSequence(uint32_t counter, flash_data_t *bootSequence);
static uint32_t BootSequenceToAntirollbackCounter(struct MDFU_PARTITION const * const partition);
static bool IsAntirollbackCounterValid(uint32_t counter);

 /*******************************************************************************
 * Public Functions
 ******************************************************************************/
/**
 * @brief Initializes the bootloader.
 */
void MDFU_BootDemoInitialize(void)
{ 
    /* Set the IRT DONE bit as early as possible to prevent IRT permissions
     * from being transferred to non-IRT code in case of errant execution. */
    if (IRT_Disable() == false)
    {
        MDFU_Reset();
    }

    /**
     * The following bits protect the BTSEQ/IRT regions from being erased during
     * bulk erase operations. This prevents roll-back issues if reset occurs
     * halfway through a firmware update.
     */
    UCPROTbits.WPUCAI = 1;
    UCPROTbits.WPUCA = 1;
    UCPROTbits.WPUCB = 1;
    UCPROTbits.EPUCB = 1;

    RAMExecutionDisable();
    
    PartitionTargetsSet();

    /* Lock the boot partition as executable only. This is important if not
     * using the IRT option to make sure that executable code is unable to
     * write to the boot partition. */    
    if(boot.modeChange(MDFU_PARTITION_MODE_EXECUTABLE & MDFU_PARTITION_MODE_READ & MDFU_PARTITION_MODE_LOCKED) != MDFU_PARTITION_STATUS_SUCCESS)
    {
        MDFU_Reset();
    }
            
    status = MDFU_COMMAND_SESSION_WAITING;
    state = BOOT_STATE_RESET;
    LED0_Initialize();
    
    BUTTON_S3_Initialize();
    MDFU_CommandInitialize();
}

/**
 * @brief Runs through the bootloader state machine
 */
void MDFU_BootDemoTasks(void)
{
    switch(state)
    {
        case BOOT_STATE_RESET:
            StateReset();
            break;

        case BOOT_STATE_BOOTING:
            StateBooting();
            break;

        case BOOT_STATE_RECOVERY:
            StateRecovery();
            break;

        case BOOT_STATE_FIRMWARE_UPDATE_MODE:
        default:    
            LED0_On();
            StateFirmwareUpdate();
            break;

    }
}

/**
 * @brief Determines if a downloaded image will become the new active image.
 * It must be both valid and newer.
 * @return bool - true if the downloaded image will become the active image
 * @details Determines whether the inactive (download) partition's newly-received
 * image is allowed to be activated. This is based on a comparison of  the 
 * anti-rollback monotonic counters between the inactive (download) partition 
 * and the active (executable) partition.
 *
 * Both counters default to 0 if unreadable (e.g. a partition holds no
 * valid image), so a partition with an unreadable counter is never
 * preferred over one with a readable, non-zero counter.
 */
bool MDFU_BootIsInstallationAllowed(void)
{
    bool isAllowed = false;

    uint32_t downloadCounter = 0U;
    uint32_t executableCounter = 0U;

    if(MDFU_Verify(&download) == MDFU_VERIFY_CODE_SUCCESS){
        (void)MDFU_HeaderItemBufferRead(&download, MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER, sizeof(downloadCounter), &downloadCounter);
    }

    (void)MDFU_HeaderItemBufferRead(&executable, MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER, sizeof(executableCounter), &executableCounter);

    if(IsAntirollbackCounterValid(executableCounter) == true){
        if(executableCounter > downloadCounter){
            isAllowed = true;
        } else if (executableCounter == downloadCounter) {
            /* If the sequence numbers are equal, then partition 1 will run. */
            isAllowed = PARTITION_ActiveGet() == 1;
        }
    }

    return isAllowed;
}

/*******************************************************************************
 * Private Functions
 ******************************************************************************/

 /*------------------------------------------------------------------------------
 * User/System specific functions
 *----------------------------------------------------------------------------*/
/**
 * @brief Determines if the user has requested to manually enter a firmware
 * update mode bypassing all image checks.
 * @return true to go to firmware update mode directly, false to continue
 * with image verification.
 */
static bool UserRequestedFirmwareUpdate(void)
{
    bool executableRequestedBootEntry = BootEntryIsRequested();
    
    /* We have recorded the executable's request to enter boot mode above,
     * clear the entry key so that the next reset will return to the 
     * executable regardless.
     */
    BootEntryRequestClear();
    
    #warning "Update this function to return 'true' when you want to stay in the boot loader, and 'false' when you want to allow a release to the executable code"
 
    /* NOTE: This might be a push button status on power up, a command from a peripheral, 
     * or whatever is specific to your boot loader implementation */    

    return BUTTON_S3_IsPressed() || executableRequestedBootEntry;
}

/**
 * @brief Disables and returns all peripherals to default state for transition
 * to the application.
 */
static void PeripheralDeinitialize(void)
{
    CRITICAL_REGION_Begin(); 
    #warning "All interrupt sources and peripherals should be disabled before starting the application.  Add any code required here to disable all interrupts and peripherals used in the bootloader."
    /* NOTE: Before starting the application, all interrupts used
    * by the bootloader must be disabled. Add code here to return
    * the peripherals/interrupts to the reset state before starting
    * the application code. Just disabling the global interrupt bit
    * is not enough. The global interrupt enable bit resets to 
    * enabled, so should be re-enabled while starting the 
    * application. Clear all peripheral interrupt enable and 
    * interrupt flags. Most peripheral interrupt bits are disabled 
    * on reset. All of these should be disabled before starting the 
    * application. Keep in mind that some software stacks may
    * pull in and enable additional peripherals (e.g. - timers). 
    * All peripheral control registers should be returned to as close
    * to the reset state as possible, call the PERIPHERAL_Deinitialize()
    * if available. 
    */
    CRITICAL_REGION_End();
}

/*------------------------------------------------------------------------------
 * User/System independent functions
 *----------------------------------------------------------------------------*/

/**
 * @brief Get a pointer to the boot sequence number of a partition
 * @param partition - target partition
 * @return uint32_t - pointer to the boot sequence number data
 */
static uint32_t const * BtseqAddressGet(struct MDFU_PARTITION const * const partition){
    return partition == &download ? 
            (uint32_t const *)INACTIVE_BTSEQ_MEMORY : 
            (uint32_t const *)ACTIVE_BTSEQ_MEMORY;
}

/**
 * @brief Indicates if the specified partition image activation is blank. 
 * @param partition - the partition to check
 * @return bool - true if blank, false otherwise
 */
static bool ActivationIsBlank(struct MDFU_PARTITION const * const partition)
{
    return BSEQ_StatusGet(BtseqAddressGet(partition)) == BOOT_SEQUENCE_STATUS_BLANK;
}

/**
 * @brief Indicates if the specified partition image activation is corrupted. 
 * NOTE - blank is not considered corrupted.
 * @param partition - the partition to check
 * @return bool - true if corrupted, false otherwise
 */
static bool ActivationIsCorrupted(struct MDFU_PARTITION const * const partition)
{
    return BSEQ_StatusGet(BtseqAddressGet(partition)) == BOOT_SEQUENCE_STATUS_INVALID;
}

/**
 * @brief Indicates if the specified partition image is valid or not. For it to
 * be valid it must be a valid boot sequence number and match the value in the
 * application header/manifest
 * 
 * @param partition - the partition to test
 * @return bool - true if valid, false otherwise
 */
static bool ActivationIsValid(struct MDFU_PARTITION const * const partition)
{
    bool isValid = false;
    uint32_t counterFromHeader = 0U;
    uint32_t counterFromBootSequence = BootSequenceToAntirollbackCounter(partition);

    (void)MDFU_HeaderItemBufferRead(partition, MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER, sizeof(counterFromHeader), &counterFromHeader);

    if ((IsAntirollbackCounterValid(counterFromHeader)) &&
        (counterFromHeader == counterFromBootSequence))
    {
        isValid = true;
    }

    return isValid;
}

/**
 * @brief Activates a partition by reading the anti-rollback counter from the
 * header/manifest, and writes the corresponding boot sequence
 * @param partition - target partition
 * @return bool - true if successful
 */
#include <stdio.h>

static bool Activate(struct MDFU_PARTITION const * partition)
{
    bool success = false;
    flash_data_t bootSequence[4] = { 0 };
    uint32_t bootSequenceAddress = (partition == &download) ? 
            MDFU_CONFIG_INACTIVE_BTSEQ_ADDRESS : 
            MDFU_CONFIG_ACTIVE_BTSEQ_ADDRESS;

    uint32_t counter = 0U;
    (void)MDFU_HeaderItemBufferRead(partition, MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER, sizeof(counter), &counter);

    if (IsAntirollbackCounterValid(counter))
    {
        AntirollbackCounterToBootSequence(counter, bootSequence);

        /* These critical regions aren't required when it is targeting the 
         * download partition, but left here for simplicity. 
         */
        CRITICAL_REGION_Begin();
        success = (FLASH_WordWrite(bootSequenceAddress, bootSequence, FLASH_UNLOCK_KEY) == FLASH_NO_ERROR);
        CRITICAL_REGION_End();
    }
    
    return success;
}

/**
 * @brief Deactivates the inactive partition if the boot sequence is equal to
 * the active partition
 * @return bool - true if the images don't match or if the inactive partition
 * was successfully deactivated on a version match.
 */
static bool InactiveDeactivateOnMatching(void)
{
    bool success = true;

    if (memcmp(INACTIVE_BTSEQ_MEMORY, ACTIVE_BTSEQ_MEMORY, 16U) == 0)
    {
        success = Deactivate(&download);
    }

    return success;
}

/**
 * @brief Deactivates an partition
 * @param partition - target partition to deactivate
 * @return bool - true if successful
 */
static bool Deactivate(struct MDFU_PARTITION const * const partition)
{
    bool success = false;

    const flash_adr_t bootSequenceAddress = (partition == &download) ? 
        MDFU_CONFIG_INACTIVE_BTSEQ_ADDRESS : 
        MDFU_CONFIG_ACTIVE_BTSEQ_ADDRESS;

    const flash_adr_t bootSequencePage = FLASH_ErasePageAddressGet(bootSequenceAddress);

    //These critical regions aren't technically needed in the inactive partition but left here for simplicity.
    CRITICAL_REGION_Begin();
    success = (FLASH_PageErase(bootSequencePage, FLASH_UNLOCK_KEY) == FLASH_NO_ERROR);
    CRITICAL_REGION_End();
    
    return success;
}

/**
 * @brief Processes the BOOT_STATE_RESET state. This handles activation of new
 * images in the inactive partition as a result of a live-download
 */
static void StateReset(void)
{
    if(UserRequestedFirmwareUpdate() == true) 
    {
        StateFirmwareUpdateEnter();
    }
    else if (ActivationIsCorrupted(&download) == true)
    {
        partitionToRecover = &download;
        state = BOOT_STATE_RECOVERY;
    }
    else if (ActivationIsValid(&download) == true)
    {
        state = BOOT_STATE_BOOTING;
    }
    else 
    {
        if(ActivationIsBlank(&download) == false)
        {
            (void)Deactivate(&download);
        }

        if (MDFU_Verify(&download) != MDFU_VERIFY_CODE_SUCCESS)
        {
            state = BOOT_STATE_BOOTING;
        }
        else
        {
            (void)Activate(&download);

            MDFU_Reset();
        }
    }
}

/**
 * @brief Processes the BOOT_STATE_BOOTING state. This handles launching of the
 * active partition code if it is valid.
 */
static void StateBooting(void)
{
    if(BSEQ_StatusGet((const uint32_t *)ACTIVE_BTSEQ_MEMORY) == BOOT_SEQUENCE_STATUS_BLANK)
    {
        StateFirmwareUpdateEnter();
    }
    else if((ActivationIsCorrupted(&executable) == true) ||
            (ActivationIsValid(&executable) == false) ||
            (MDFU_Verify(&executable) != MDFU_VERIFY_CODE_SUCCESS))
    {
        partitionToRecover = &executable;
        state = BOOT_STATE_RECOVERY;
    }
    else
    {
        ExecutableLaunch();
    }
}

/**
 * @brief Processes the BOOT_STATE_FIRMWARE_UPDATE_MODE state. This handles 
 * receiving a new firmware image, and it completes successfully, launching.
 */
static void StateFirmwareUpdate(void)
{    
    status = MDFU_CommandProcess();

    if (status == MDFU_COMMAND_SESSION_COMPLETE)
    {
        if((MDFU_Verify(&executable) == MDFU_VERIFY_CODE_SUCCESS) &&
           (Deactivate(&executable) == true) &&
           (Activate(&executable) == true) &&
           (InactiveDeactivateOnMatching() == true))
        {
            ExecutableLaunch();
        }
    }
}

/**
 * @brief Processes the BOOT_STATE_RECOVERY state. This handle when an image
 * has been identified as corrupted/invalid.
 */
static void StateRecovery(void)
{
    //Analyze the failing partition.
    if (MDFU_RecoveryAuthorized() == true)
    {
        Deactivate(partitionToRecover);
        MDFU_Reset();
    }
    else
    {
        StateFirmwareUpdateEnter();
    }
}

/**
 * @brief Launches the application/executable code section.
 * @details locks/sets the required permissions for both the 
 * executable (active partition) and download (inactive partition) flash 
 * protection regions.
 */
static void ExecutableLaunch(void)
{       
    /* Make the download partition readable, writeable, and locked before launching the application. */
    /* Make the executable partition executable, readable, write protected, and locked. */
    if ((download.modeChange(MDFU_PARTITION_MODE_READ & MDFU_PARTITION_MODE_WRITE & MDFU_PARTITION_MODE_LOCKED) == MDFU_PARTITION_STATUS_SUCCESS) &&
        (executable.modeChange(MDFU_PARTITION_MODE_EXECUTABLE & MDFU_PARTITION_MODE_READ & MDFU_PARTITION_MODE_LOCKED) == MDFU_PARTITION_STATUS_SUCCESS) )
    {
        /* Make sure all peripheral interrupts and global interrupts used by the bootloader are restored to hardware defaults. */
        PeripheralDeinitialize();
        executable.run();
    }

    StateFirmwareUpdateEnter();
}

/**
 * @brief Disables RAM execution
 */
static void RAMExecutionDisable(void)
{
    CRITICAL_REGION_Begin();

   /* RAM execution is disabled at this point to prevent the risk of unauthenticated code execution.
    * If your application requires execution from RAM, ensure that all data loaded into RAM is properly
    * authenticated to maintain the Chain of Trust by verifying that all executed code has been authenticated.
    *
    * The BMXIRAML and BMXIRAMH registers specify the lower (inclusive) and upper (exclusive) boundary
    * addresses for instruction RAM. Setting both registers to the same value effectively disables RAM execution.
    * To enforce this configuration, the BMXIRAMLLK and BMXIRAMHLK lock registers are set to 1. Please note
    * that these locks remain active until the next device reset and cannot be cleared via software.
    */
    RAM_EXECUTION_Disable();
    RAM_EXECUTION_Lock();

    // If RAM execution disable or lock fails reset.
    if((RAM_EXECUTION_IsDisabled() == false) || (RAM_EXECUTION_IsLocked() == false))
    {
        MDFU_Reset();
    }
    
    CRITICAL_REGION_End();
}

/**
 * @brief Determines if a firmware update entry request has come from the
 * application code. 
 * @return bool - true to force entry into firmware update mode.
 */
static bool BootEntryIsRequested(void)
{
    return (MDFU_BOOT_ENTRY_KEY == bootEntryKey);
}

/**
 * @brief Clears the prior firmware update entry request.
 */
static void BootEntryRequestClear(void)
{
    bootEntryKey = 0;
}

/**
 * @brief Sets the panel/partition settings for the executable/download flash
 * protection regions
 */
static void PartitionTargetsSet(void)
{
    unsigned int active = PARTITION_ActiveGet();
    unsigned int inactive = PARTITION_InactiveGet();

    if ((flashRegion1.partitionSet(active) == false) || 
        (flashRegion2.partitionSet(inactive) == false))
    {
        MDFU_Reset();
    }
}

/**
 * @brief Marks the executable partition as read/write and not executable so a
 * new image can be written into it, then transitions the state machine
 * to firmware update mode.
 */
static void StateFirmwareUpdateEnter(void)
{
    (void)executable.modeChange(MDFU_PARTITION_MODE_READ & MDFU_PARTITION_MODE_WRITE);

    state = BOOT_STATE_FIRMWARE_UPDATE_MODE;
}

/**
 * @brief Calculates the 128-bit boot sequence number from the anti-rollback
 * monotonic counter.
 * @param[in] counter - anti-rollback monotonic counter (increases each version). Valid values 0x001 - 0xFFF.
 * @param[out] bootSequence - the calculate boot sequence number
 * 
 * @details - Example conversions:
 *   COUNTER | Boot Sequence Number
 *   --------|------------------------------------
 *   0x001   | 00000000 00000000 00000000 00001FFE
 *   0x002   | 00000000 00000000 00000000 00002FFD
 *   0xFFE   | 00000000 00000000 00000000 00FFE001
 *   0xFFF   | 00000000 00000000 00000000 00FFF000
 */
static void AntirollbackCounterToBootSequence(uint32_t counter, flash_data_t *bootSequence)
{
    flash_data_t ibseq = (counter) & COUNTER_VALUE_MASK;
    flash_data_t bseq = (~counter) & COUNTER_VALUE_MASK;

    bootSequence[0] = (ibseq << 12) | bseq;
    bootSequence[1] = 0;
    bootSequence[2] = 0;
    bootSequence[3] = 0;
}

/**
 * @brief Calculates the anti-rollback monotonic counter from the boot sequence
 * number.
 * @param[in] partition - partition to read boot sequence from
 * @return uint32_t - calculated anti-rollback counter value. 0 if the boot 
 * sequence is either blank or invalid. 
 * 
 * @details - Example conversions:
 *   Boot Sequence Number                | COUNTER
 *   ------------------------------------|--------
 *   00000000 00000000 00000000 00001FFE | 0x001
 *   00000000 00000000 00000000 00002FFD | 0x002
 *   00000000 00000000 00000000 00FFE001 | 0xFFE
 *   00000000 00000000 00000000 00FFF000 | 0xFFF
 *   FFFFFFFF FFFFFFFF FFFFFFFF FFFFFFFF | 0x000 (blank)
 *   00000000 00000000 00000000 00000FFF | 0x000 (invalid)
 *   00000000 00000000 00000000 00001FF0 | 0x000 (invalid)
 */
static uint32_t BootSequenceToAntirollbackCounter(struct MDFU_PARTITION const * const partition)
{
    uint32_t const * btseqAddress = BtseqAddressGet(partition);
    uint32_t counter = 0;
    
    if(BSEQ_StatusGet(btseqAddress) == BOOT_SEQUENCE_STATUS_VALID){
        /* The counter = ibseq */
        counter = (*btseqAddress >> 12) & COUNTER_VALUE_MASK;
    }

    return counter;
}

/**
 * @brief Checks if the anti-rollback counter is a valid value
 * @param counter - the anti-rollback counter
 * @return bool - true if valid / false if invalid
 */
static bool IsAntirollbackCounterValid(uint32_t counter){
    return (counter > 0) && (counter <= COUNTER_VALUE_MAXIMUM);
}