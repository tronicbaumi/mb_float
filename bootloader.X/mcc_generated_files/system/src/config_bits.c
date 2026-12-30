/**
 * CONFIGURATION_BITS Generated Driver Source File 
 * 
 * @file      configuration_bits.c
 *            
 * @defgroup  config_bits_driver Config Bits Driver
 *            
 * @brief     Device Configuration Bits using dsPIC MCUs
 *
 * @version   PLIB Version 1.1.0
 *
 * @skipline  Device : dsPIC33AK128MC106
*/

/*
© [2025] Microchip Technology Inc. and its subsidiaries.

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

// Configuration bits: selected in the GUI

// secured boot loader (MDFU_SECURE, see bootloader.X/README.md)
#if defined(__has_include)
#if __has_include("secure_boot_options.h")
#include "secure_boot_options.h"
#endif
#endif

// FCP
#if defined(MDFU_SECURE) && MDFU_SECURE
#pragma config FCP_CP = ON    //no read back with a programmer (a chip erase removes it)
#else
#pragma config FCP_CP = OFF    //Memory protection enable bit->Memory protection is disabled
#endif
#pragma config FCP_CRC = OFF    //CRC enable bit->CRC is disabled
#pragma config FCP_WPUCA = OFF    //User configuration areas write protection enable bits->Protection is disabled

// FICD
#pragma config FICD_JTAGEN = OFF    //JTAG enable bit->JTAG is disabled
#pragma config FICD_NOBTSWP = BTSWP_DISABLED    //BOOTSWP instruction disable bit->BOOTSWP instruction is disabled (dsPIC33AK512MC510)

// FDEVOPT
#pragma config FDEVOPT_ALTI2C1 = OFF    //Alternate I2C1 pins selection bit->Primary I2C1 pins are used
#pragma config FDEVOPT_ALTI2C2 = OFF    //Alternate I2C2 pins selection bit->Primary I2C2 pins are used
#pragma config FDEVOPT_ALTI2C3 = OFF    //Alternate I2C3 pins selection bit->Primary I2C3 pins are used (dsPIC33AK512MC510)
#pragma config FDEVOPT_BISTDIS = OFF    //Hardware RAM test disable bit->RAM test after reset is enabled
#pragma config FDEVOPT_SPI2PIN = OFF    //SPI2 peripheral pin selection disable bit->SPI2 pins are selected by peripheral pin selection feature

// FWDT
#pragma config FWDT_WINDIS = ON    //Watchdog Timer Window Disable bit->Watchdog Timer operates in Non-Window mode
#pragma config FWDT_SWDTMPS = PS1    //Sleep Mode Watchdog Timer Post Scaler select bits->1:1
#pragma config FWDT_RCLKSEL = BFRC244    //Watchdog Timer Clock select bits->WDT Run Mode uses 32.78kHz clock from BFRC/244
#pragma config FWDT_RWDTPS = PS1    //Run Mode Watchdog Timer Post Scaler select bits->1:1
#pragma config FWDT_WDTWIN = WIN25    //Watchdog Timer Window Size Select bits->WDT Window is 25% of WDT period
#pragma config FWDT_WDTEN = SW    //Watchdog Timer Enable bit->WDT is controlled by software, use WDTCON.ON bit
#pragma config FWDT_WDTRSTEN = ON    //Watchdog Timer Reset Enable bit->WDT event generates a reset
#pragma config FWDT_WDTNVMSTL = ON    //WDT Stall During NVM Operation->Stall WDT During NVM Operation (dsPIC33AK512MC510)

/* -----------------------------------------------------------------------------
 * Flash Protection Region 0
 * -----------------------------------------------------------------------------
 * PARTITION: boot
 * ADDRESS RANGE: 0x800000-0x805FFF
 * TYPE: IRT
 * PERMISSIONS ON RESET: 
 *     Execution: Enabled
 *     Read: Enabled
 *     Write: Disabled
 * 
 * The boot partition needs to be immutable as it is the foundation for the 
 * security of the device.  This requires the boot partition to be write
 * protected.  Read and execution permissions are required for code execution.
 */
// FPR0CTRL
#pragma config FPR0CTRL_RDIS = OFF    //Region protection disable bit->Protection is enabled
#pragma config FPR0CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510)
#pragma config FPR0CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510)
#pragma config FPR0CTRL_EX = ON    //Execute permission bit->Code execution is enabled
#pragma config FPR0CTRL_RD = ON    //Read permission bit->Read operation is enabled
#pragma config FPR0CTRL_WR = OFF    //Write permission bit->Write and erase operation is disabled
#pragma config FPR0CTRL_CRC = ON    //CRC enable bit->NVM controller CRC calculation is enabled
#pragma config FPR0CTRL_RTYPE = IRT    //Region type selection bits->Immutable root of trust (IRT) region

// FPR0ST
#pragma config FPR0ST_START = 0x000    //Region start address bits

// FPR0END
#if defined(MDFU_SECURE) && MDFU_SECURE
#pragma config FPR0END_END = 0x009    //boot loader up to 0x809FFF
#else
#pragma config FPR0END_END = 0x005    //Region end address bits
#endif

/* -----------------------------------------------------------------------------
 * Flash Protection Region 1
 * -----------------------------------------------------------------------------
 * PARTITION: executable
 * ADDRESS RANGE: 0x806000-0x87FFFF
 * TYPE: Firmware
 * PERMISSIONS ON RESET: 
 *     Execution: Disabled
 *     Read: Enabled
 *     Write: Disabled
 * 
 * This partition is for the executable application code.  
 * 
 * This flash region is configured for execution disabled on reset.  The code 
 * inside the executable partition needs to be authenticated before it is 
 * allowed to be run which is why this flash region has execution disabled by 
 * default.
 * 
 * This partition is write disabled on reset as we don't want any accidental
 * or malicious code modifications to this section.
 * 
 * This partition should be locked until next reset before handing code control
 * over to the executable partition.
 */
// FPR1CTRL
#pragma config FPR1CTRL_RDIS = OFF    //Region protection disable bit->Protection is enabled
#pragma config FPR1CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510)
#pragma config FPR1CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510)
#pragma config FPR1CTRL_EX = OFF    //Execute permission bit->Code execution is disabled
#pragma config FPR1CTRL_RD = ON    //Read permission bit->Read operation is enabled
#pragma config FPR1CTRL_WR = OFF    //Write permission bit->Write and erase operation is disabled
#pragma config FPR1CTRL_CRC = ON    //CRC enable bit->NVM controller CRC calculation is enabled
#pragma config FPR1CTRL_RTYPE = FIRMWARE    //Region type selection bits->Firmware configurable region

// FPR1ST
#if defined(MDFU_SECURE) && MDFU_SECURE
#pragma config FPR1ST_START = 0x00A    //application from 0x80A000
#else
#pragma config FPR1ST_START = 0x006    //Region start address bits
#endif

// FPR1END
#if defined(MDFU_SECURE) && MDFU_SECURE
#pragma config FPR1END_END = 0x01E    //application up to 0x81EFFF
#else
#pragma config FPR1END_END = 0x7ff    //Region end address bits
#endif

#if defined(MDFU_SECURE) && MDFU_SECURE
// security version counter 0x81F000, written by the boot loader only
// FPR2CTRL
#pragma config FPR2CTRL_RDIS = OFF    //Region protection disable bit->Protection is disabled
#pragma config FPR2CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510)
#pragma config FPR2CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510)
#pragma config FPR2CTRL_EX = OFF    //Execute permission bit->Code execution is enabled
#pragma config FPR2CTRL_RD = ON    //Read permission bit->Read operation is enabled
#pragma config FPR2CTRL_WR = OFF    //Write permission bit->Write and erase operation is enabled
#pragma config FPR2CTRL_CRC = ON    //CRC enable bit->NVM controller CRC calculation is enabled
#pragma config FPR2CTRL_RTYPE = FIRMWARE    //Region type selection bits->Firmware configurable region

// FPR2ST
#pragma config FPR2ST_START = 0x01F    //Region start address bits

// FPR2END
#pragma config FPR2END_END = 0x01F    //Region end address bits
#else
// FPR2CTRL
#pragma config FPR2CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR2CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510)
#pragma config FPR2CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510)
#pragma config FPR2CTRL_EX = ON    //Execute permission bit->Code execution is enabled
#pragma config FPR2CTRL_RD = ON    //Read permission bit->Read operation is enabled
#pragma config FPR2CTRL_WR = ON    //Write permission bit->Write and erase operation is enabled
#pragma config FPR2CTRL_CRC = ON    //CRC enable bit->NVM controller CRC calculation is enabled
#pragma config FPR2CTRL_RTYPE = FIRMWARE    //Region type selection bits->Firmware configurable region

// FPR2ST
#pragma config FPR2ST_START = 0x7ff    //Region start address bits

// FPR2END
#pragma config FPR2END_END = 0x7ff    //Region end address bits
#endif

// FPR3CTRL
#pragma config FPR3CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR3CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510)
#pragma config FPR3CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510)
#pragma config FPR3CTRL_EX = ON    //Execute permission bit->Code execution is enabled
#pragma config FPR3CTRL_RD = ON    //Read permission bit->Read operation is enabled
#pragma config FPR3CTRL_WR = ON    //Write permission bit->Write and erase operation is enabled
#pragma config FPR3CTRL_CRC = ON    //CRC enable bit->NVM controller CRC calculation is enabled
#pragma config FPR3CTRL_RTYPE = FIRMWARE    //Region type selection bits->Firmware configurable region

// FPR3ST
#pragma config FPR3ST_START = 0x7ff    //Region start address bits

// FPR3END
#pragma config FPR3END_END = 0x7ff    //Region end address bits

// FPR4CTRL
#pragma config FPR4CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR4CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510)
#pragma config FPR4CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510)
#pragma config FPR4CTRL_EX = ON    //Execute permission bit->Code execution is enabled
#pragma config FPR4CTRL_RD = ON    //Read permission bit->Read operation is enabled
#pragma config FPR4CTRL_WR = ON    //Write permission bit->Write and erase operation is enabled
#pragma config FPR4CTRL_CRC = ON    //CRC enable bit->NVM controller CRC calculation is enabled
#pragma config FPR4CTRL_RTYPE = FIRMWARE    //Region type selection bits->Firmware configurable region

// FPR4ST
#pragma config FPR4ST_START = 0x7ff    //Region start address bits

// FPR4END
#pragma config FPR4END_END = 0x7ff    //Region end address bits

// FPR5CTRL
#pragma config FPR5CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR5CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510)
#pragma config FPR5CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510)
#pragma config FPR5CTRL_EX = ON    //Execute permission bit->Code execution is enabled
#pragma config FPR5CTRL_RD = ON    //Read permission bit->Read operation is enabled
#pragma config FPR5CTRL_WR = ON    //Write permission bit->Write and erase operation is enabled
#pragma config FPR5CTRL_CRC = ON    //CRC enable bit->NVM controller CRC calculation is enabled
#pragma config FPR5CTRL_RTYPE = FIRMWARE    //Region type selection bits->Firmware configurable region

// FPR5ST
#pragma config FPR5ST_START = 0x7ff    //Region start address bits

// FPR5END
#pragma config FPR5END_END = 0x7ff    //Region end address bits

// FPR6CTRL
#pragma config FPR6CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR6CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510)
#pragma config FPR6CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510)
#pragma config FPR6CTRL_EX = ON    //Execute permission bit->Code execution is enabled
#pragma config FPR6CTRL_RD = ON    //Read permission bit->Read operation is enabled
#pragma config FPR6CTRL_WR = ON    //Write permission bit->Write and erase operation is enabled
#pragma config FPR6CTRL_CRC = ON    //CRC enable bit->NVM controller CRC calculation is enabled
#pragma config FPR6CTRL_RTYPE = FIRMWARE    //Region type selection bits->Firmware configurable region

// FPR6ST
#pragma config FPR6ST_START = 0x7ff    //Region start address bits

// FPR6END
#pragma config FPR6END_END = 0x7ff    //Region end address bits

// FPR7CTRL
#pragma config FPR7CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR7CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510)
#pragma config FPR7CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510)
#pragma config FPR7CTRL_EX = ON    //Execute permission bit->Code execution is enabled
#pragma config FPR7CTRL_RD = ON    //Read permission bit->Read operation is enabled
#pragma config FPR7CTRL_WR = ON    //Write permission bit->Write and erase operation is enabled
#pragma config FPR7CTRL_CRC = ON    //CRC enable bit->NVM controller CRC calculation is enabled
#pragma config FPR7CTRL_RTYPE = FIRMWARE    //Region type selection bits->Firmware configurable region

// FPR7ST
#pragma config FPR7ST_START = 0x7ff    //Region start address bits

// FPR7END
#pragma config FPR7END_END = 0x7ff    //Region end address bits

/* -----------------------------------------------------------------------------
 * FIRT - Immutable Root of Trust Enable bit 
 * -----------------------------------------------------------------------------
 * When enabled, the FIRT bit protects IRT regions from being accessed by 
 * firmware outside of the IRT partition. Any attempt to access an IRT region 
 * from non-IRT space will result in a bus error trap.
 * 
 * For development and debugging purposes, this bit is left disabled. However, 
 * it should be enabled in production. Additionally, this bit must be enabled to 
 * demonstrate the IRT protection functionality shown in the flash protection 
 * examples provided with this demo. 
 * 
 */
#if !(defined(MDFU_SECURE) && MDFU_SECURE)
#warning "The FIRT bit prevents non-IRT code from accessing IRT code and should be enabled once development is complete and before to releasing to production. It is currently disabled to allow for debugging."
#endif
// FIRT
#if defined(MDFU_SECURE) && MDFU_SECURE
#pragma config FIRT_IRT = ON    //the application cannot read the boot loader region (keys)
#else
#pragma config FIRT_IRT = OFF    //Immutable Root of Trust enable bit->Immutable root of trust (IRT) regions are disabled
#endif

// FSECDBG
#pragma config FSECDBG_SECDBG = OFF    //Secure debug enable bit->Secure debug is disabled

// FPED
#if defined(SECURE_PERMANENT_LOCK) && SECURE_PERMANENT_LOCK
#pragma config FPED_ICSPPED = ON    //PERMANENT: a programmer can never erase or program this chip again
#else
#pragma config FPED_ICSPPED = OFF    //ICSP Program and Erase disable bit->ICSP can program and erase
#endif

// FEPUCB
#if defined(SECURE_PERMANENT_LOCK) && SECURE_PERMANENT_LOCK
#pragma config FEPUCB_EPUCB = 0x84C1F396    //PERMANENT: the configuration words above can not be erased
#else
#pragma config FEPUCB_EPUCB = 0xffffffff    //UCB erase protection bits
#endif

// FWPUCB
#pragma config FWPUCB_WPUCB = 0xffffffff    //UCB write protection bits

#pragma message("This generated MCC Melody content with device json version 5.12.5 is most compatible with dsPIC33AK-MC_DFP v1.2.125.")

/**
 End of File
*/

// FBOOT (dsPIC33AK512MC510)
#pragma config FBOOT_BTMODE = SINGLE    //Device Boot Mode Configuration bits->Device is in Single Boot mode
#pragma config FBOOT_PROG = OFF    //Boot mode configuration word programmed bit->Boot Mode Configuration Word Not Programmed
