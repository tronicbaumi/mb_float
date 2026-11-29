/*
Copyright (c) [2025] Microchip Technology Inc.  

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

#include <stdint.h>
#include "flash_region0.h"
#include "mdfu_config.h"

#include <xc.h>

#ifdef __XC__
#define PR0LOCK_Write(value) (PR0LOCK = (value))
#define PR0LOCK_Read() (PR0LOCK)

#define PR0CTRL_Write(value) (PR0CTRL = (value))
#define PR0CTRL_Read() (PR0CTRL)

#if defined(MDFU_CONFIG_PARTITION_COUNT)
#define PartitionCount() MDFU_CONFIG_PARTITION_COUNT
#else
/* Older projects may not define MDFU_CONFIG_PARTITION_COUNT. Default to a
 * single partition so that only partition 1 is considered valid by
 * IsPartitionValid(). Unlike flash_region0.c, partitionSet() in this file
 * always performs the partition-select write and readback check; it is not a
 * no-op even when there is only a single partition. */
#define PartitionCount() 1U
#endif

#endif

#define FLASH_REGION_KEY                0xB7370000U
#define FLASH_REGION_KEY_MASK           0xFFFF0000U

#define FLASH_REGION_LOCKED_UNTIL_RESET 0x00000001UL
#define FLASH_REGION_LOCKED             0x00000000UL
#define FLASH_REGION_UNLOCKED           0x00000003UL
#define FLASH_REGION_LOCK_MASK          0x00000003UL

#define FLASH_REGION_CONTROL_PERMISSIONS_MASK       0x00000070U
#define FLASH_REGION_CONTROL_PARTITION_SELECT_MASK      0x00003000U

static bool IsPartitionValid(unsigned int partition);

static bool Region0PermissionsSet(enum FLASH_REGION_PERMISSION permissions, bool lockUntilReset){
    const uint32_t lockOption = lockUntilReset ? FLASH_REGION_LOCKED_UNTIL_RESET : FLASH_REGION_LOCKED;
    uint32_t pr0ctrlUpdate = PR0CTRL_Read();
    bool result = true;
    
    PR0LOCK_Write(FLASH_REGION_KEY | FLASH_REGION_UNLOCKED);
    
    /* Disable all permissions. */
    pr0ctrlUpdate &= ~FLASH_REGION_CONTROL_PERMISSIONS_MASK;
    
    /* Re-enable the desired permissions. The permissions parameter is the 
     * inverse of the desired register settings so invert first. */
    pr0ctrlUpdate |= ~permissions;
    
    /* Write the new value to the register */
    PR0CTRL_Write(pr0ctrlUpdate);
    
    /* Lock the region */
    PR0LOCK_Write(FLASH_REGION_KEY | lockOption);
    
    if(((PR0LOCK_Read() & FLASH_REGION_LOCK_MASK) != lockOption) ||
       ((PR0CTRL_Read() & FLASH_REGION_CONTROL_PERMISSIONS_MASK) != ~permissions)) 
    {
        result = false;
    }
    
    return result;
}

/*
     * @brief       Sets the partition select for the flash region, targeting
     *              the specified partition. This is the multi-partition
     *              implementation; it always attempts to update the partition
     *              select bits and verifies the change took effect.
     * @param[in]   unsigned int partition - The partition number to target (1 or 2).
     * @return      bool - true if the change was successful, false if the
     *              partition is out of range or the readback did not match
     *              the requested value.
     */
static bool Region0PartitionSet(unsigned int partition){
    uint32_t pr0ctrlUpdate = PR0CTRL_Read();
    bool result = true;

    /* Partition is within valid range */
    if(IsPartitionValid(partition)){
        /* Clear Partition selection bits. */
        pr0ctrlUpdate &= ~FLASH_REGION_CONTROL_PARTITION_SELECT_MASK;
        
        /* Select the desired partition. */
        pr0ctrlUpdate |= ((uint32_t)partition << 12U);
        
        /* Unlock the region so the partition select bits can be written. */
        PR0LOCK_Write(FLASH_REGION_KEY | FLASH_REGION_UNLOCKED);

        /* Write the new value to the register */
        PR0CTRL_Write(pr0ctrlUpdate);

        /* Re-lock the region now that the partition select has been updated. */
        PR0LOCK_Write(FLASH_REGION_KEY | FLASH_REGION_LOCKED);

        /* No other values have changed */
        if(PR0CTRL_Read() != pr0ctrlUpdate)
        {
            result = false;
        }
    } else {                                                                                                              
        result = false;                                                                                                   
    }
    
    return result;
}

static bool IsPartitionValid(unsigned int partition)
{
    return ((0U < partition) && (partition <= (unsigned int)PartitionCount()));
}

const struct FLASH_REGION flashRegion0 = {
   .permissionsSet = Region0PermissionsSet,
   .partitionSet = Region0PartitionSet
};