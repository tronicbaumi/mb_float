/*
Copyright (c) [2026] Microchip Technology Inc.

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

#include "mdfu_partition.h"
#include "mdfu_partition_executable.h"
#include "mdfu_config.h"

/************************* Prototypes **************************/
static size_t Read(uint32_t offset, size_t length, void *buffer);
static enum MDFU_PARTITION_STATUS Write(uint32_t address, size_t length, uint8_t const *const data);
static enum MDFU_PARTITION_STATUS Copy(const struct MDFU_PARTITION *source);
static enum MDFU_PARTITION_STATUS ModeChange(enum MDFU_PARTITION_MODE mode);
static enum MDFU_PARTITION_STATUS Hash(enum MDFU_PARTITION_HASH_ALGORITHM algorithm, uint32_t offset, uint32_t length, uint8_t *digest);
static enum MDFU_PARTITION_STATUS Erase(void);
static enum MDFU_PARTITION_STATUS Run(void);

/************************* Public **************************/
const struct MDFU_PARTITION executable = {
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
            (offset >= MDFU_CONFIG_EXECUTABLE_LENGTH) ||
            (length > MDFU_CONFIG_EXECUTABLE_LENGTH) ||
            (endOffset > MDFU_CONFIG_EXECUTABLE_LENGTH));
} 

/**
 * @brief    Reads the specified memory from the executable partition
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
        (void)memcpy(buffer, (void*)(MDFU_CONFIG_EXECUTABLE_SIGNATURE_ORIGIN + offset), length);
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
    /* Unused parameters */
    (void)offset;
    (void)length;
    (void)data;

    return MDFU_PARTITION_STATUS_OPERATION_FAILED;
}

/**
 * @brief    Copy not implemented for single partition bootloading.
 * @return   enum PARTITION_STATUS - Status indicating copy failed and is not implemented for single partition bootloading.
 */
static enum MDFU_PARTITION_STATUS Copy(const struct MDFU_PARTITION *source)
{
    /* Unused parameters */
    (void)source;

    return MDFU_PARTITION_STATUS_OPERATION_FAILED;
}

/**
 * @brief    Erase is not supported for this partition.
 * @return   Always returns MDFU_PARTITION_STATUS_OPERATION_FAILED
 */
static enum MDFU_PARTITION_STATUS Erase(void)
{
    return MDFU_PARTITION_STATUS_OPERATION_FAILED;
}

/**
 * @brief    Run is not supported for this partition.
 * @return   Always returns MDFU_PARTITION_STATUS_OPERATION_FAILED
 */
static enum MDFU_PARTITION_STATUS Run(void)
{
    return MDFU_PARTITION_STATUS_OPERATION_FAILED;
}

/**
 * @brief    Changes the mode of operation of the partition
 * @param    enum MDFU_PARTITION_MODE mode - the mode of operation to set the drive
 *           into.  This is the logical AND of all of the modes required (of type
 *           enum MDFU_PARTITION_MODE).  For example:
 *               ModeChange (MDFU_PARTITION_MODE_READ & MDFU_PARTITION_MODE_WRITE);
 * @return   enum MDFU_PARTITION_STATUS - status of the requested mode change
 */
static enum MDFU_PARTITION_STATUS ModeChange(enum MDFU_PARTITION_MODE mode)
{
    (void)mode;

    return MDFU_PARTITION_STATUS_OPERATION_FAILED;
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