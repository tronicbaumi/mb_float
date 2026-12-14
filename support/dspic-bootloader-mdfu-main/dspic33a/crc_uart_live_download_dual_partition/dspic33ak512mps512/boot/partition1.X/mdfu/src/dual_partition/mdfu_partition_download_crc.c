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

#include <string.h>
#include <stdint.h>
#include <stdbool.h>

#include "mdfu_partition.h"
#include "mdfu_partition_download.h"
#include "mdfu_config.h"
#include "flash.h"
#include "flash_types.h"
#include "critical_region.h"
#include "flash_region.h"

extern const struct FLASH_REGION flashRegion2;

#define MINIMUM_DEVICE_WRITE_SIZE_INSTRUCTIONS (4UL)
#define MINIMUM_DEVICE_WRITE_SIZE_BYTES (MINIMUM_DEVICE_WRITE_SIZE_INSTRUCTIONS * 4UL)

#ifndef DOWNLOAD_MEMORY_READ
#define DOWNLOAD_MEMORY_READ(destination, source, length) (void)memcpy(destination, (const void*)(source), length)
#endif

/************************* Prototypes **************************/
static size_t Read(uint32_t offset, size_t length, void *buffer);
static enum MDFU_PARTITION_STATUS Write(uint32_t address, size_t length, uint8_t const *const data);
static enum MDFU_PARTITION_STATUS Erase(void);
static enum MDFU_PARTITION_STATUS Copy(const struct MDFU_PARTITION *source);
static enum MDFU_PARTITION_STATUS Run(void);
static enum MDFU_PARTITION_STATUS ModeChange(enum MDFU_PARTITION_MODE mode);
static enum MDFU_PARTITION_STATUS Hash(enum MDFU_PARTITION_HASH_ALGORITHM algorithm, uint32_t offset, uint32_t length, uint8_t *digest);

/************************* Public **************************/
const struct MDFU_PARTITION download = {
    .read = &Read,
    .write = &Write,
    .erase = &Erase,
    .copy = &Copy,
    .run = &Run,
    .modeChange = &ModeChange,
    .hash = &Hash
};

/************************* Private **************************/
/**
 * @brief    Checks if the arguments given for offset length and pointer to data are invalid
 * @param    uint32_t offset - offset into partition should be less than partition length
 * @param    size_t length - Number of bytes should be less than partition length
 * @param    void * pointer - Pointer should be non-null value
 * @return   boolean result of above rules including if values sum to in this partition
 */
static bool ArgumentsAreInvalid(uint32_t offset, size_t length, void const * const pointer)
{
    const uint32_t endOffset = offset + (uint32_t)length;

    return  ((NULL == pointer) ||
            (offset >= MDFU_CONFIG_DOWNLOAD_LENGTH) ||
            (length > MDFU_CONFIG_DOWNLOAD_LENGTH) ||
            (endOffset > MDFU_CONFIG_DOWNLOAD_LENGTH));
}

/**
 * @brief    Reads the specified memory from the download partition
 * @param    uint32_t offset - offset into the partition to start reading from
 * @param    size_t length - amount of data to read from partition
 * @param    void* buffer - pointer to where to write the data that is read
 * @return   size_t - the amount of data actually read
 */
static size_t Read(uint32_t offset, size_t length, void *buffer)
{
    size_t amountRead = 0;

    if(ArgumentsAreInvalid(offset, length, buffer) == false){
        amountRead = length;
        DOWNLOAD_MEMORY_READ(buffer, (MDFU_CONFIG_DOWNLOAD_SIGNATURE_ORIGIN + offset), length);
    }

    return amountRead;
}

/**
 * @brief    Writes data to the specified address in memory. This is to be called by the client's MDFU Firmware Update Layer when
 *           a write chunk command has been received from the MDFU Command Processor Layer
 * @param    uint32_t offset - offset for the write operation.  Must be aligned to hardware write requirements.
 * @param    size_t length - Number of bytes to be written
 * @param    uint8_t const * const - Pointer to the buffer containing data to be written
 * @return   Status indicating if the write operation was successful and if not, what error occurred
 */
static enum MDFU_PARTITION_STATUS Write(uint32_t offset, size_t length, uint8_t const *const data)
{
    enum MDFU_PARTITION_STATUS status = MDFU_PARTITION_STATUS_SUCCESS;

    if(ArgumentsAreInvalid(offset, length, data))
    {
        status = MDFU_PARTITION_STATUS_INVALID_ARGUMENT;
    }
    else
    {
        uint32_t count = 0;
        while(count < length)
        {
            uint32_t remaining = (uint32_t)length - count;
            uint32_t flashData[MINIMUM_DEVICE_WRITE_SIZE_INSTRUCTIONS];
            uint32_t toCopy = remaining > MINIMUM_DEVICE_WRITE_SIZE_BYTES ? MINIMUM_DEVICE_WRITE_SIZE_BYTES : remaining;
            (void)memset(flashData, 0xFF, sizeof(flashData));
            (void)memcpy((void*)flashData, &data[count], toCopy);

            enum FLASH_RETURN_STATUS wordWriteStatus = FLASH_WordWrite(MDFU_CONFIG_DOWNLOAD_ORIGIN + offset + count, flashData, FLASH_UNLOCK_KEY);
            if(wordWriteStatus != FLASH_NO_ERROR)
            {
                status = MDFU_PARTITION_STATUS_OPERATION_FAILED;
                break;
            }
            count += toCopy;
        }
    }

    return status;
}

/**
 * @brief    Erases the entire download partition in preparation for write operations. This is to be called by the client's
 *           MDFU Firmware Update Layer when a start transfer command has been received from the MDFU Command Processor Layer
 * @return   Status indicating if the erase operation was successful
 */
static enum MDFU_PARTITION_STATUS Erase(void)
{
    enum MDFU_PARTITION_STATUS status = MDFU_PARTITION_STATUS_SUCCESS;

    /* The panel argument only serves as a bounds check inside FLASH_BulkErase; the
     * erase always targets the inactive partition via FLASH_INACTIVE_PARTITION_ERASE_OPCODE
     * regardless of the panel value passed. FLASH_PANEL_2 is used as an in-range value. */
    enum FLASH_RETURN_STATUS eraseStatus = FLASH_BulkErase(FLASH_PANEL_2, FLASH_UNLOCK_KEY);

    if(eraseStatus != FLASH_NO_ERROR)
    {
        status = MDFU_PARTITION_STATUS_OPERATION_FAILED;
    }

    return status;
}

/**
 * @brief    Copy not implemented for this partition.
 * @return   enum PARTITION_STATUS - Status indicating copy failed and is not implemented for this partition.
 */
static enum MDFU_PARTITION_STATUS Copy(const struct MDFU_PARTITION *source)
{
    /* Unused parameters */
    (void)source;

    return MDFU_PARTITION_STATUS_OPERATION_FAILED;
}

/**
 * @brief    Run not implemented for this partition.
 * @param    struct MDFU_PARTITION const * const - Pointer to the partition to be copied
 * @return   Status indicating if the copy operation was successful
 */
static enum MDFU_PARTITION_STATUS Run(void)
{
    return MDFU_PARTITION_STATUS_OPERATION_FAILED;
}

/**
 * @brief    Changes the mode of operation of the partition.
 * @param    enum MDFU_PARTITION_MODE mode - the mode of operation to set the partition into.
 * @return   enum MDFU_PARTITION_STATUS - Status indicating if the mode change was successful.
 */
static enum MDFU_PARTITION_STATUS ModeChange(enum MDFU_PARTITION_MODE mode)
{
    enum MDFU_PARTITION_STATUS status = MDFU_PARTITION_STATUS_MODE_UNSUPPORTED;

    CRITICAL_REGION_Begin();

    if(mode == (MDFU_PARTITION_MODE_READ))
    {
        enum FLASH_REGION_PERMISSION permissions = (FLASH_REGION_PERMISSION_READ_ENABLED);
        status = flashRegion2.permissionsSet(permissions, false) ? MDFU_PARTITION_STATUS_SUCCESS : MDFU_PARTITION_STATUS_LOCKED;
    }
    else if(mode == (enum MDFU_PARTITION_MODE)(MDFU_PARTITION_MODE_READ & MDFU_PARTITION_MODE_WRITE))
    {
        enum FLASH_REGION_PERMISSION permissions = (FLASH_REGION_PERMISSION_READ_ENABLED & FLASH_REGION_PERMISSION_WRITE_ENABLED);
        status = flashRegion2.permissionsSet(permissions, false) ? MDFU_PARTITION_STATUS_SUCCESS : MDFU_PARTITION_STATUS_LOCKED;
    }
    else if(mode == (enum MDFU_PARTITION_MODE)(MDFU_PARTITION_MODE_READ & MDFU_PARTITION_MODE_LOCKED))
    {
        enum FLASH_REGION_PERMISSION permissions = (FLASH_REGION_PERMISSION_READ_ENABLED);
        status = flashRegion2.permissionsSet(permissions, true) ? MDFU_PARTITION_STATUS_SUCCESS : MDFU_PARTITION_STATUS_LOCKED;
    }
    else if(mode == (enum MDFU_PARTITION_MODE)(MDFU_PARTITION_MODE_READ & MDFU_PARTITION_MODE_WRITE & MDFU_PARTITION_MODE_LOCKED))
    {
        enum FLASH_REGION_PERMISSION permissions = (FLASH_REGION_PERMISSION_READ_ENABLED & FLASH_REGION_PERMISSION_WRITE_ENABLED);
        status = flashRegion2.permissionsSet(permissions, true) ? MDFU_PARTITION_STATUS_SUCCESS : MDFU_PARTITION_STATUS_LOCKED;
    }
    else
    {
    }

    CRITICAL_REGION_End();

    return status;
}

/**
 * @brief      Hash not implemented for CRC verification.
 * @return     enum PARTITION_STATUS - Status indicating hash failed and is not implemented for CRC verification.
 */
static enum MDFU_PARTITION_STATUS Hash(enum MDFU_PARTITION_HASH_ALGORITHM algorithm, uint32_t offset, uint32_t length, uint8_t *digest)
{
    /* Unused parameters */
    (void)algorithm;
    (void)offset;
    (void)length;
    (void)digest;

    return MDFU_PARTITION_STATUS_OPERATION_FAILED;
}
