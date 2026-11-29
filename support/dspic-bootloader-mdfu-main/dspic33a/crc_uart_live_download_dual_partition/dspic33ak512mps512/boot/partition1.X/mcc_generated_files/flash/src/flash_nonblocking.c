/**
 * FLASH Generated Driver Source File
 *
 * @file      flash.c
 *
 * @ingroup   flashdriver
 *
 * @brief     This is the generated driver source file for FLASH driver
 *
 * @skipline @version   Firmware Driver Version 1.0.0
 *
 * @skipline @version   PLIB Version 1.0.9
 *
 * @skipline  Device : dsPIC33AK512MPS512
*/

/*disclaimer*/

#include <stddef.h>
#include "../flash_nonblocking.h"

enum FLASH_PROGRAM_ERASE_ERROR_CODE {
    ERROR_INVALID_OP = 1,
    ERROR_SECURITY_ACCESS_VIOLATION,
    ERROR_FLASH_PANEL_CONTROL_LOGIC,
    ERROR_ROW_OP_SYSTEM_BUS,
    ERROR_ROW_OP_WARM_RESET
};

static bool lock = false;


// Section: Driver Interface
const struct FLASH_INTERFACE flash = {
    .PageErase = FLASH_PageErase,
    .BulkErase = FLASH_BulkErase,
    .Read = FLASH_Read,
    .Write = FLASH_WordWrite,
    .RowWrite = FLASH_RowWrite,
    .PageAddressGet = FLASH_ErasePageAddressGet,
    .PageOffsetGet = FLASH_ErasePageOffsetGet,
    .NonBlockingPageErase = NULL,
    .NonBlockingBulkErase = NULL,
    .NonBlockingRead = NULL,
    .NonBlockingWordWrite = NULL,
    .NonBlockingRowWrite = NULL,
    .NonBlockingPolledPageErase = FLASH_NonBlockingPolledPageErase,
    .NonBlockingPolledBulkErase = FLASH_NonBlockingPolledBulkErase,
    .NonBlockingPolledRead = FLASH_NonBlockingPolledRead,
    .NonBlockingPolledWordWrite = FLASH_NonBlockingPolledWordWrite,
    .NonBlockingPolledRowWrite = FLASH_NonBlockingPolledRowWrite,
    .OperationStatusGet = FLASH_OperationStatusGet

};




enum FLASH_RETURN_STATUS FLASH_OperationStatusGet(void)
{
    enum FLASH_RETURN_STATUS flashReturnStatus = FLASH_NO_ERROR;
    if(1U == NVMCONbits.WR)
    {
        flashReturnStatus = FLASH_OP_BUSY;
    }
    else
    {
        if(1U == NVMCONbits.WRERR)
        {
            flashReturnStatus =  FLASH_WRITE_ERROR;
        }
        else if(ERROR_INVALID_OP == NVMCONbits.WREC)
        {
            flashReturnStatus = FLASH_INVALID_OEPRATION;
        }
        else if(ERROR_SECURITY_ACCESS_VIOLATION == NVMCONbits.WREC)
        {
            flashReturnStatus = FLASH_SECURITY_ACCESS_CONTROL_ERROR;
        }
        else if(ERROR_FLASH_PANEL_CONTROL_LOGIC == NVMCONbits.WREC)
        {
            flashReturnStatus = FLASH_PANEL_CONTROL_LOGIC_ERROR;
        }
        else if(ERROR_ROW_OP_SYSTEM_BUS == NVMCONbits.WREC)
        {
            flashReturnStatus = FLASH_ROW_OP_SYSTEM_BUS_ERROR;
        }
        else if(ERROR_ROW_OP_WARM_RESET == NVMCONbits.WREC)
        {
            flashReturnStatus = FLASH_ROW_OP_WARM_RESET_ERROR;
        }
        else
        {
            flashReturnStatus = FLASH_NO_ERROR;
        }
        lock = false;
    }
    return flashReturnStatus;
}


enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledPageErase(flash_adr_t flashAddress, flash_key_t unlockKey)
{
    enum FLASH_RETURN_STATUS flashReturnStatus = FLASH_OP_IN_PROGRESS;
    if(false == lock)
    {
        if(unlockKey != (flash_key_t)FLASH_UNLOCK_KEY)
        {
            flashReturnStatus = FLASH_INVALID_KEY;
        }
        if (0U != (flashAddress & ~FLASH_ERASE_PAGE_MASK))
        {
            flashReturnStatus = FLASH_INVALID_ADDRESS;
        }
        else if(0U != NVMCONbits.WR)
        {
            flashReturnStatus = FLASH_OP_BUSY;
        }
        else
        {
            lock = true;
            NVMADR = flashAddress;
            NVMCON = FLASH_PAGE_ERASE_OPCODE;
            NVMCONbits.WR = 1U;
            lock = false;
        }
    }
    return flashReturnStatus;
}
enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledBulkErase(enum FLASH_PANEL panel, flash_key_t unlockKey)
{
    enum FLASH_RETURN_STATUS flashReturnStatus = FLASH_OP_IN_PROGRESS;
    if(false == lock)
    {
        if(unlockKey != (flash_key_t)FLASH_UNLOCK_KEY)
        {
            flashReturnStatus = FLASH_INVALID_KEY;
        }
        else if (panel >= FLASH_PANEL_MAX_PANELS)
        {
            flashReturnStatus = FLASH_INVALID_ADDRESS;
        }
        else if(0U != NVMCONbits.WR)
        {
            flashReturnStatus = FLASH_OP_BUSY;
        }
        else
        {
            lock = true;
            NVMCON = FLASH_INACTIVE_PARTITION_ERASE_OPCODE;
            NVMCONbits.WR = 1U;
            lock = false;
        }
    }
    return flashReturnStatus;
}


enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledWordWrite(flash_adr_t flashAddress, flash_data_t *data, flash_key_t unlockKey)
{
    enum FLASH_RETURN_STATUS flashReturnStatus = FLASH_OP_IN_PROGRESS;
    if(false == lock)
    {
        if (NULL == data)
        {
            flashReturnStatus = FLASH_INVALID_DATA;
        }
        else if(unlockKey != (flash_key_t)FLASH_UNLOCK_KEY)
        {
            flashReturnStatus = FLASH_INVALID_KEY;
        }
        else if (0U != (flashAddress % FLASH_ADDRESS_MASK))
        {
            flashReturnStatus = FLASH_INVALID_ADDRESS;
        }
        else if(0U != NVMCONbits.WR)
        {
            flashReturnStatus = FLASH_OP_BUSY;
        }
        else
        {
            lock = true;
            NVMDATA0 = *data;
            NVMDATA1 = *(data + 1U);
            NVMDATA2 = *(data + 2U);
            NVMDATA3 = *(data + 3U);

            NVMADR = flashAddress;
            NVMCON = FLASH_WORD_WRITE_OPCODE;

            NVMCONbits.WR = 1U;
            lock = false;

        }
    }
    return flashReturnStatus;
}

enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledRowWrite(flash_adr_t flashAddress, flash_data_t *data, flash_key_t unlockKey)
{
    enum FLASH_RETURN_STATUS flashReturnStatus = FLASH_OP_IN_PROGRESS;
    if(false == lock)
    {
        if (NULL == data)
        {
            flashReturnStatus = FLASH_INVALID_DATA;
        }
        else if(unlockKey != (flash_key_t)FLASH_UNLOCK_KEY)
        {
            flashReturnStatus = FLASH_INVALID_KEY;
        }
        else if (0U != (flashAddress % FLASH_ADDRESS_MASK))
        {
            flashReturnStatus = FLASH_INVALID_ADDRESS;
        }
        else if(0U != NVMCONbits.WR)
        {
            flashReturnStatus = FLASH_OP_BUSY;
        }
        else
        {
            lock = true;
            NVMSRCADR = (uint32_t)data;
            NVMADR = flashAddress;
            NVMCON = FLASH_ROW_WRITE_OPCODE;

            NVMCONbits.WR = 1U;
            lock = false;
        }
    }
    return flashReturnStatus;
}


enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledRead(flash_adr_t flashAddress, size_t count, flash_data_t *data)
{
    flash_adr_t *flashReadAddress = (flash_adr_t *)flashAddress;
    enum FLASH_RETURN_STATUS flashReturnStatus = FLASH_OP_BUSY;

    if(false == lock)
    {
        if ((NULL == data) || (0U == count))
        {
            flashReturnStatus = FLASH_INVALID_DATA;
        }
        else if (0U != (flashAddress % FLASH_ADDRESS_MASK))
        {
            flashReturnStatus = FLASH_INVALID_ADDRESS;
        }
        else if(0U != NVMCONbits.WR)
        {
            flashReturnStatus = FLASH_OP_BUSY;
        }
        else
        {
            uint32_t index;
            lock = true;
            for(index = 0; index < count ; index++)
            {
                *data = *(flashReadAddress+index);
                data++;
            }

            flashReturnStatus = FLASH_NO_ERROR;

            // Now that the read is done, the lock can be cleared.
            lock = false;
        }
    }
    return flashReturnStatus;
}

