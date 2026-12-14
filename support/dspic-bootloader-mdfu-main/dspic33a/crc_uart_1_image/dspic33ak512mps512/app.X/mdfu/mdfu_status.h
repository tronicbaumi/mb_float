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
/**
 * @file mdfu_status.h
 * @brief MDFU project-wide status codes.
 *
 * All modules in the MDFU solution share this single status enumeration.
 * Positive values indicate in-progress states, zero indicates success, and
 * negative values indicate terminal error conditions.
 *
 * Error codes are grouped by module using block allocation to prevent value
 * collisions when new codes are added.
 */

#ifndef MDFU_STATUS_H
#define MDFU_STATUS_H

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Project-wide status codes for all MDFU non-blocking operations.
 */
enum MDFU_STATUS {
    /* Success */
    MDFU_STATUS_SUCCESS = 0,

    /* In-progress */
    MDFU_STATUS_BUSY = 1, 
                   
    /* Verification errors */
    MDFU_STATUS_VERIFICATION_ERROR_MIN = -1000,
    MDFU_STATUS_VERIFICATION_INVALID_PARTITION,
    MDFU_STATUS_VERIFICATION_INVALID_INTEGRITY_CHECK, 
    MDFU_STATUS_VERIFICATION_INVALID_HEADER, 
    MDFU_STATUS_VERIFICATION_INVALID_SIGNATURE,
    MDFU_STATUS_VERIFICATION_FAILURE_UNKNOWN, 

     /* Partition errors */
    MDFU_STATUS_PARTITION_ERROR_MIN = -900,
    MDFU_STATUS_PARTITION_MODE_UNSUPPORTED,
    MDFU_STATUS_PARTITION_LOCKED,
    MDFU_STATUS_PARTITION_INVALID_ARGUMENT,
    MDFU_STATUS_PARTITION_OPERATION_FAILED,
    MDFU_STATUS_PARTITION_OPERATION_UNSUPPORTED,

    /* Transport errors */
    MDFU_STATUS_TRANSPORT_FAIL_INTEGRITY_CHECK_ERROR = -800,
    MDFU_STATUS_TRANSPORT_FAIL_TOO_SHORT,
    MDFU_STATUS_TRANSPORT_FAIL_TOO_LONG,
    MDFU_STATUS_TRANSPORT_FAIL,
    MDFU_STATUS_TRANSPORT_INVALID_ARG,
};

#ifdef __cplusplus
}
#endif

#endif
