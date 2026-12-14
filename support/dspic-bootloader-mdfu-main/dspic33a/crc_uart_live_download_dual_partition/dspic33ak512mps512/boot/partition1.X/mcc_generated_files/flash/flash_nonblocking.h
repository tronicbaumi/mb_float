
/**
 * FLASH Generated Driver Header File
 *
 * @file         flash.h
 *
 * @ingroup      flashdriver
 *
 * @brief        FLASH driver using dsPIC MCUs
 *
 * @skipline @version   Firmware Driver Version 1.0.0
 *
 * @skipline @version   PLIB Version 1.0.9
 *
 * @skipline     Device : dsPIC33AK512MPS512
*/

/*disclaimer*/

#ifndef FLASH_NONBLOCKING_H
#define FLASH_NONBLOCKING_H


#ifdef __cplusplus
extern "C" {
#endif

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "xc.h"
#include "../flash/flash.h"


// Section: Data Type Definitions

/**
 * @ingroup flashdriver
 * @brief This function initializes the nvm controller.
 * @return  void
 */
void FLASH_Initialize(void);

/**
 * @ingroup flashdriver
 * @brief This function gets the status of nvm controller.
 * @return  returns the status of the previous operation.
 */
enum FLASH_RETURN_STATUS FLASH_OperationStatusGet(void);

/**
 * @ingroup flashdriver
 * @brief This function erases a page.
 * @param[in]  flashAddress : Flash address
 * @param[in]  unlockKey : Flash unlock key
 * @return  FLASH_RETURN_STATUS : returns FLASH_NO_ERROR if operation is successful, if the operation is in progress then it returns FLASH_OP_IN_PROGRESS,
 *          if there is a previous operation in progress then it returns FLASH_OP_BUSY , in case of any unsuccessful operation  it returns errors like
 *          FLASH_INVALID_ADDRESS, FLASH_WRITE_ERROR
 * This function locks flash operations to prevent multiple access. Make sure to call FLASH_OperationStatusGet() after calling FLASH_NonBlockingPolledPageErase() to release the lock.
 */
enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledPageErase(flash_adr_t flashAddress, flash_key_t unlockKey);

/**
 * @ingroup flashdriver
 * @brief his function erases a partition (most of the devices support only inactive panel erase).
 * @param[in]  panel : Flash Panel ( 0 = active panel , 1 = inactive panel)
 * @param[in]  unlockKey : Flash unlock key
 * @return  FLASH_RETURN_STATUS : returns FLASH_NO_ERROR if operation is successful, if the operation is in progress then it returns FLASH_OP_IN_PROGRESS,
 *          if there is a previous operation in progress then it returns FLASH_OP_BUSY , in case of any unsuccessful operation  it returns errors like
 *          FLASH_INVALID_ADDRESS, FLASH_WRITE_ERROR
 * This function locks flash operations to prevent multiple access. Make sure to call FLASH_OperationStatusGet() after calling FLASH_NonBlockingPolledPageErase() to release the lock.
 */
enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledBulkErase(enum FLASH_PANEL panel, flash_key_t unlockKey);
/**
 * @ingroup flashdriver
 * @brief This function erases a panel.
 * @param[in]  panel : Flash panel to erase
 * @param[in]  unlockKey : Flash unlock key
 * @return  * @return  returns FLASH_NO_ERROR if operation is successful, if the operation is in progress then it returns FLASH_OP_IN_PROGRESS,
 *          if there is a previous operation in progress then it returns FLASH_OP_BUSY , in case of any unsuccessful operation  it returns errors like
 *          FLASH_INVALID_ADDRESS, FLASH_WRITE_ERROR
 * This function locks flash operations to prevent multiple access. This function locks flash operations to prevent multiple access. Make sure to call FLASH_OperationStatusGet() after calling FLASH_NonBlockingPolledPageErase() to release the lock.
 */
enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledBulkErase(enum FLASH_PANEL panel, flash_key_t unlockKey);


/**
 * @ingroup flashdriver
 * @brief This function writes the specified data to the specified address.
 * @param[in]  flashAddress : Flash address
 * @param[in]  data : Pointer of the data to be written.
 * @param[in]  unlockKey : Flash unlock Key.
 * This function locks flash operations to prevent multiple access. Make sure to call FLASH_OperationStatusGet() after calling FLASH_NonBlockingPolledWordWrite() to release the lock.
 * @return  FLASH_RETURN_STATUS: returns FLASH_NO_ERROR if operation is successful, if the operation is in progress then it returns FLASH_OP_IN_PROGRESS,
 *          if there is a previous operation in progress then it returns FLASH_OP_BUSY , in case of any unsuccessful operation  it returns errors like
 *          FLASH_INVALID_ADDRESS, FLASH_INVALID_DATA
 */
enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledWordWrite(flash_adr_t flashAddress, flash_data_t *data, flash_key_t unlockKey);

/**
 * @ingroup flashdriver
 * @brief This function writes the specified data to the specified address.
 * @param[in]  flashAddress : Flash address
 * @param[in]  data : Pointer of the data to be written
 * @param[in]  unlockKey : Flash unlock Key.
 * @return  FLASH_RETURN_STATUS: returns FLASH_NO_ERROR if operation is successful, if the operation is in progress then it returns FLASH_OP_IN_PROGRESS,
 *          if there is a previous operation in progress then it returns FLASH_OP_BUSY , in case of any unsuccessful operation  it returns errors like
 *          FLASH_INVALID_ADDRESS, FLASH_INVALID_DATA
 * This function locks flash operations to prevent multiple access. Make sure to call FLASH_OperationStatusGet() after calling FLASH_NonBlockingPolledRowWrite() to release the lock.
 */
enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledRowWrite(flash_adr_t flashAddress, flash_data_t *data, flash_key_t unlockKey);

/**
 * @ingroup flashdriver
 * @brief This function reads the data from the specified address.
 * @param[in]  flashAddress : Flash address of
 * @param[out]  data : Pointer to read the data
 * @return  FLASH_RETURN_STATUS: returns FLASH_NO_ERROR if operation is successful, if the operation is in progress then it returns FLASH_OP_IN_PROGRESS,
 *          if there is a previous operation in progress then it returns FLASH_OP_BUSY , in case of any unsuccessful operation  it returns errors like
 *          FLASH_INVALID_ADDRESS, FLASH_INVALID_DATA
 */
enum FLASH_RETURN_STATUS FLASH_NonBlockingPolledRead(flash_adr_t flashAddress, size_t count, flash_data_t *data);


#ifdef __cplusplus
}
#endif

#endif    /* FLASH_NONBLOCKING_H */
