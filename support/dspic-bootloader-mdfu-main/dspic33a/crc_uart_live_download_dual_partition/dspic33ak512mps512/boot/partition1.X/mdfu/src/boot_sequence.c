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

#include "../boot_sequence.h"
#include <stdint.h>
#include <stdbool.h>

/******************************************************************************/
/* Private Functions                                                          */
/******************************************************************************/

static bool IsBlank(const uint32_t* words)
{
    return (words[0] == 0xFFFFFFFFU) && 
           (words[1] == 0xFFFFFFFFU) && 
           (words[2] == 0xFFFFFFFFU) && 
           (words[3] == 0xFFFFFFFFU);
}

static bool IsComplementValid(const uint32_t* words)
{
    uint32_t btseqn = words[0] & 0xFFFU;
    uint32_t ibtseqn = (words[0] >> 12) & 0xFFFU;
    return btseqn == (~ibtseqn & 0xFFFU);
}

static bool IsReservedBitsZero(const uint32_t* words)
{
    uint32_t word0_reserved = words[0] & 0xFF000000U;
    return (word0_reserved | words[1] | words[2] | words[3]) == 0U;
}

static bool IsValueFFF(const uint32_t* words)
{
    uint32_t btseqn = words[0] & 0xFFFU;
    return btseqn == 0xFFFU;
}

/******************************************************************************/
/* Public Functions                                                           */
/******************************************************************************/

enum BOOT_SEQUENCE_STATUS BSEQ_StatusGet(const uint32_t* boot_sequence)
{
    enum BOOT_SEQUENCE_STATUS result = BOOT_SEQUENCE_STATUS_VALID;

    if(boot_sequence == NULL){
        result = BOOT_SEQUENCE_STATUS_INVALID;
    }
    else if(IsBlank(boot_sequence)){
        result = BOOT_SEQUENCE_STATUS_BLANK;
    }
    else if(!IsComplementValid(boot_sequence)){
        result = BOOT_SEQUENCE_STATUS_INVALID;
    }
    else if(!IsReservedBitsZero(boot_sequence)){
        result = BOOT_SEQUENCE_STATUS_INVALID;
    }
    else if(IsValueFFF(boot_sequence)){
        result = BOOT_SEQUENCE_STATUS_INVALID;
    }
    else
    {
    }

    return result;
}