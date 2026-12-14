/**
 * CONFIGURATION_BITS Generated Driver Source File 
 * 
 * @file      configuration_bits.c
 *            
 * @defgroup  config_bits_driver Config Bits Driver
 *            
 * @brief     Device Configuration Bits using dsPIC MCUs
 *
 * @version   PLIB Version 1.1.2
 *
 * @skipline  Device : dsPIC33AK512MPS512
*/

/*
© [2026] Microchip Technology Inc. and its subsidiaries.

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

#ifdef PARTITION_1
// Configuration bits for partition 1

// FCP
#pragma config FCP_CP = OFF    //Memory protection enable bit.->Memory protection is disabled.
#pragma config FCP_CRC = OFF    //CRC enable bit.->CRC is disabled.
#pragma config FCP_WPUCA = OFF    //User configuration areas write protection enable bits.->Protection is disabled.

// FICD
#pragma config FICD_JTAGEN = OFF    //JTAG enable bit.->JTAG is disabled.
#pragma config FICD_NOBTSWP = BTSWP_DISABLED    //BOOTSWP instruction disable bit->BOOTSWP instruction is disabled

// FDEVOPT
#pragma config FDEVOPT_ALTI2C1 = OFF    //Alternate I2C1 pins selection bit.->Primary I2C1 pins are used.
#pragma config FDEVOPT_ALTI2C2 = OFF    //Alternate I2C2 pins selection bit.->Primary I2C2 pins are used.
#pragma config FDEVOPT_ALTI2C3 = OFF    //Alternate I2C3 pins selection bit.->Primary I2C3 pins are used.
#pragma config FDEVOPT_BISTDIS = OFF    //Hardware RAM test disable bit.->RAM test is disabled
#pragma config FDEVOPT_SPI2PIN = OFF    //SPI2 peripheral pin selection disable bit.->SPI2 pins are selected by peripheral pin selection feature.

// FWDT
#pragma config FWDT_WINDIS = ON    //Watchdog Timer Window Disable bit->Watchdog Timer operates in Non-Window mode
#pragma config FWDT_SWDTMPS = PS1024    //Sleep Mode Watchdog Timer Post Scaler select bits->1:1024
#pragma config FWDT_RWDTPS = PS1024    //Run Mode Watchdog Timer Post Scaler select bits->1:1024
#pragma config FWDT_WDTWIN = WIN25    //Watchdog Timer Window Select bits->WDT Window is 25% of WDT period
#pragma config FWDT_WDTEN = SW    //Watchdog Timer Enable bit->WDT is controlled by software, use WDTCON.ON bit
#pragma config FWDT_WDTRSTEN = ON    //Watchdog Timer Reset Enable bit->WDT Event Generates a Reset
#pragma config FWDT_WDTNVMSTL = ON    //WDT Stall During NVM Operation->Stall WDT During NVM Operation

/* -----------------------------------------------------------------------------
 * Flash Protection Region 0
 * -----------------------------------------------------------------------------
 * PARTITION: boot
 * ADDRESS RANGE: 0x800000-0x806FFF / 0xC00000-0xC06FFF
 * TYPE: IRT
 * PERMISSIONS ON RESET: 
 *     Execution: Enabled
 *     Read: Enabled
 *     Write: Disabled
 *     Partition: Both
 * 
 * The boot partition needs to be immutable as it is the foundation for the 
 * security of the device.  This requires the boot partition to be write
 * protected.  Read and execution permissions are required for code execution.
 */
// FPR0CTRL
#pragma config FPR0CTRL_RDIS = OFF    //Region protection disable bit->Protection is enabled
#pragma config FPR0CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting information restricted to address only
#pragma config FPR0CTRL_EX = ON    //Execute permission bit.->Code execution is enabled.
#pragma config FPR0CTRL_RD = ON    //Read permission bit.->Read operation is enabled.
#pragma config FPR0CTRL_WR = OFF    //Write permission bit.->Write and erase operation is disabled
#pragma config FPR0CTRL_CRC = ON    //CRC enable bit.->NVM controller CRC calculation is enabled.
#pragma config FPR0CTRL_RTYPE = IRT    //Region type selection bits.->Immutable root of trust (IRT) region.
#pragma config FPR0CTRL_PSEL = BOTH    //Partition Select->Both Panels

// FPR0ST
#pragma config FPR0ST_START = 0x000    //Region start address bits.

// FPR0END
#pragma config FPR0END_END = 0x006    //Region end address bits.

/* -----------------------------------------------------------------------------
 * Flash Protection Region 1
 * -----------------------------------------------------------------------------
 * PARTITION: application (partition 1)
 * ADDRESS RANGE: 0x807000-0x83EFFF / 0xC07000-0xC3EFFF
 * TYPE: FIRMWARE
 * PERMISSIONS ON RESET: 
 *     Execution: Disabled
 *     Read: Enabled
 *     Write: Disabled
 *     Partition: Partition 1
 * 
 * This could be the active or inactive partition based on the reset. The
 * permissions will need to be changed by the bootloader depending on if the 
 * partition is active or inactive.
 */
// FPR1CTRL
#pragma config FPR1CTRL_RDIS = OFF    //Region protection disable bit->Protection is enabled
#pragma config FPR1CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting information restricted to address only
#pragma config FPR1CTRL_EX = OFF    //Execute permission bit.->Code execution is disabled
#pragma config FPR1CTRL_RD = ON    //Read permission bit.->Read operation is enabled.
#pragma config FPR1CTRL_WR = OFF    //Write permission bit.->Write and erase operation is disabled
#pragma config FPR1CTRL_CRC = ON    //CRC enable bit.->NVM controller CRC calculation is enabled.
#pragma config FPR1CTRL_RTYPE = FIRMWARE    //Region type selection bits.->Firmware configurable region.
#pragma config FPR1CTRL_PSEL = PANEL1    //Partition Select->Panel 1

// FPR1ST
#pragma config FPR1ST_START = 0x007    //Region start address bits.

// FPR1END
#pragma config FPR1END_END = 0x03E    //Region end address bits.

/* -----------------------------------------------------------------------------
 * Flash Protection Region 2
 * -----------------------------------------------------------------------------
 * PARTITION: application (partition 2)
 * ADDRESS RANGE: 0x807000-0x83EFFF / 0xC07000-0xC3EFFF
 * TYPE: FIRMWARE
 * PERMISSIONS ON RESET: 
 *     Execution: Disabled
 *     Read: Enabled
 *     Write: Disabled
 *     Partition: Partition 2
 * 
 * This could be the active or inactive partition based on the reset. The
 * permissions will need to be changed by the bootloader depending on if the 
 * partition is active or inactive.
 */
// FPR2CTRL
#pragma config FPR2CTRL_RDIS = OFF    //Region protection disable bit->Protection is enabled
#pragma config FPR2CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting information restricted to address only
#pragma config FPR2CTRL_EX = OFF    //Execute permission bit.->Code execution is disabled
#pragma config FPR2CTRL_RD = ON    //Read permission bit.->Read operation is enabled.
#pragma config FPR2CTRL_WR = OFF    //Write permission bit.->Write and erase operation is disabled
#pragma config FPR2CTRL_CRC = ON    //CRC enable bit.->NVM controller CRC calculation is enabled.
#pragma config FPR2CTRL_RTYPE = FIRMWARE    //Region type selection bits.->Firmware configurable region.
#pragma config FPR2CTRL_PSEL = PANEL2    //Partition Select->Panel 2

// FPR2ST
#pragma config FPR2ST_START = 0x007    //Region start address bits.

// FPR2END
#pragma config FPR2END_END = 0x03E    //Region end address bits.

/* -----------------------------------------------------------------------------
 * Flash Protection Region 3
 * -----------------------------------------------------------------------------
 * PARTITION: BSEQ
 * ADDRESS RANGE: 0x83F000-0x83FFFF / 0xC3F000-0xC3FFFF
 * TYPE: IRT
 * PERMISSIONS ON RESET: 
 *     Execution: Disabled
 *     Read: Enabled
 *     Write: Enabled
 *     Partition: Both
 */
// FPR3CTRL
#pragma config FPR3CTRL_RDIS = OFF    //Region protection disable bit->Protection is enabled
#pragma config FPR3CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting information restricted to address only
#pragma config FPR3CTRL_EX = OFF    //Execute permission bit.->Code execution is disabled
#pragma config FPR3CTRL_RD = ON    //Read permission bit.->Read operation is enabled.
#pragma config FPR3CTRL_WR = ON    //Write permission bit.->Write and erase operation is enabled.
#pragma config FPR3CTRL_CRC = ON    //CRC enable bit.->NVM controller CRC calculation is enabled.
#pragma config FPR3CTRL_RTYPE = IRT    //Region type selection bits.->Immutable root of trust (IRT) region.
#pragma config FPR3CTRL_PSEL = BOTH    //Partition Select->Both Panels

// FPR3ST
#pragma config FPR3ST_START = 0x03F    //Region start address bits.

// FPR3END
#pragma config FPR3END_END = 0x03F    //Region end address bits.

/* -----------------------------------------------------------------------------
 * Flash Protection Region 4
 * -----------------------------------------------------------------------------
 * PARTITION: Not used / Disabled
 * ADDRESS RANGE: N/A
 * TYPE: N/A
 */
// FPR4CTRL
#pragma config FPR4CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR4CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting information restricted to address only
#pragma config FPR4CTRL_EX = ON    //Execute permission bit.->Code execution is enabled.
#pragma config FPR4CTRL_RD = ON    //Read permission bit.->Read operation is enabled.
#pragma config FPR4CTRL_WR = ON    //Write permission bit.->Write and erase operation is enabled.
#pragma config FPR4CTRL_CRC = ON    //CRC enable bit.->NVM controller CRC calculation is enabled.
#pragma config FPR4CTRL_RTYPE = FIRMWARE    //Region type selection bits.->Firmware configurable region.
#pragma config FPR4CTRL_PSEL = BOTH    //Partition Select->Both Panels

// FPR4ST
#pragma config FPR4ST_START = 0x7ff    //Region start address bits.

// FPR4END
#pragma config FPR4END_END = 0x7ff    //Region end address bits.

/* -----------------------------------------------------------------------------
 * Flash Protection Region 5
 * -----------------------------------------------------------------------------
 * PARTITION: Not used / Disabled
 * ADDRESS RANGE: N/A
 * TYPE: N/A
 */
// FPR5CTRL
#pragma config FPR5CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR5CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting information restricted to address only
#pragma config FPR5CTRL_EX = ON    //Execute permission bit.->Code execution is enabled.
#pragma config FPR5CTRL_RD = ON    //Read permission bit.->Read operation is enabled.
#pragma config FPR5CTRL_WR = ON    //Write permission bit.->Write and erase operation is enabled.
#pragma config FPR5CTRL_CRC = ON    //CRC enable bit.->NVM controller CRC calculation is enabled.
#pragma config FPR5CTRL_RTYPE = FIRMWARE    //Region type selection bits.->Firmware configurable region.
#pragma config FPR5CTRL_PSEL = BOTH    //Partition Select->Both Panels

// FPR5ST
#pragma config FPR5ST_START = 0x7ff    //Region start address bits.

// FPR5END
#pragma config FPR5END_END = 0x7ff    //Region end address bits.

/* -----------------------------------------------------------------------------
 * Flash Protection Region 6
 * -----------------------------------------------------------------------------
 * PARTITION: Not used / Disabled
 * ADDRESS RANGE: N/A
 * TYPE: N/A
 */
// FPR6CTRL
#pragma config FPR6CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR6CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting information restricted to address only
#pragma config FPR6CTRL_EX = ON    //Execute permission bit.->Code execution is enabled.
#pragma config FPR6CTRL_RD = ON    //Read permission bit.->Read operation is enabled.
#pragma config FPR6CTRL_WR = ON    //Write permission bit.->Write and erase operation is enabled.
#pragma config FPR6CTRL_CRC = ON    //CRC enable bit.->NVM controller CRC calculation is enabled.
#pragma config FPR6CTRL_RTYPE = FIRMWARE    //Region type selection bits.->Firmware configurable region.
#pragma config FPR6CTRL_PSEL = BOTH    //Partition Select->Both Panels

// FPR6ST
#pragma config FPR6ST_START = 0x7ff    //Region start address bits.

// FPR6END
#pragma config FPR6END_END = 0x7ff    //Region end address bits.

/* -----------------------------------------------------------------------------
 * Flash Protection Region 7
 * -----------------------------------------------------------------------------
 * PARTITION: Not used / Disabled
 * ADDRESS RANGE: N/A
 * TYPE: N/A
 */
// FPR7CTRL
#pragma config FPR7CTRL_RDIS = ON    //Region protection disable bit->Protection is disabled
#pragma config FPR7CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting information restricted to address only
#pragma config FPR7CTRL_EX = ON    //Execute permission bit.->Code execution is enabled.
#pragma config FPR7CTRL_RD = ON    //Read permission bit.->Read operation is enabled.
#pragma config FPR7CTRL_WR = ON    //Write permission bit.->Write and erase operation is enabled.
#pragma config FPR7CTRL_CRC = ON    //CRC enable bit.->NVM controller CRC calculation is enabled.
#pragma config FPR7CTRL_RTYPE = FIRMWARE    //Region type selection bits.->Firmware configurable region.
#pragma config FPR7CTRL_PSEL = BOTH    //Partition Select->Both Panels

// FPR7ST
#pragma config FPR7ST_START = 0x7ff    //Region start address bits.

// FPR7END
#pragma config FPR7END_END = 0x7ff    //Region end address bits.

#warning "The FIRT bit prevents non-IRT code from accessing IRT code and should be enabled once development is complete and before to releasing to production. It is currently disabled to allow for debugging."
// FIRT
#pragma config FIRT_IRT = OFF    //Immutable Root of Trust Enable bit->Immutable root of trust (IRT) regions are disabled

// FSECDBG
#pragma config FSECDBG_SECDBG = OFF    //Secure Debug Enable bit->Secure Debug is Disabled

// FPED
#pragma config FPED_ICSPPED = OFF    //ICSP Program and Erase disable bit->ICSP can program and erase

// FEPUCB
#pragma config FEPUCB_EPUCB = 0xffffffff    //User Config B Page Erase Protect bits

// FWPUCB
#pragma config FWPUCB_WPUCB = 0xffffffff    //UCB Write Protection bits

// FBOOT
#pragma config FBOOT_BTMODE = DUAL    //Device Boot Mode Configuration bits->Device is in Dual Boot mode
#pragma config FBOOT_PROG = OFF    //Boot mode configuration word programmed bit->Boot Mode Configuration Word Not Programmed

#pragma message("This generated MCC Melody content with device json version 5.16.1 is most compatible with dsPIC33AK-MP_DFP v1.4.260.")

#endif 

#ifdef PARTITION_2
// Configuration bits for partition 2
// FCP
#pragma config FCP_CP = OFF    //Memory protection enable bit.->Memory protection is disabled.
#pragma config FCP_CRC = OFF    //CRC enable bit.->CRC is disabled.
#pragma config FCP_WPUCA = OFF    //User configuration areas write protection enable bits.->Protection is disabled.

// FICD
#pragma config FICD_JTAGEN = OFF    //JTAG enable bit.->JTAG is disabled.
#pragma config FICD_NOBTSWP = BTSWP_DISABLED    //BOOTSWP instruction disable bit->BOOTSWP instruction is disabled

// FDEVOPT
#pragma config FDEVOPT_ALTI2C1 = OFF    //Alternate I2C1 pins selection bit.->Primary I2C1 pins are used.
#pragma config FDEVOPT_ALTI2C2 = OFF    //Alternate I2C2 pins selection bit.->Primary I2C2 pins are used.
#pragma config FDEVOPT_ALTI2C3 = OFF    //Alternate I2C3 pins selection bit.->Primary I2C3 pins are used.
#pragma config FDEVOPT_BISTDIS = OFF    //Hardware RAM test disable bit.->RAM test is disabled
#pragma config FDEVOPT_SPI2PIN = OFF    //SPI2 peripheral pin selection disable bit.->SPI2 pins are selected by peripheral pin selection feature.

// FWDT
#pragma config FWDT_WINDIS = ON    //Watchdog Timer Window Disable bit->Watchdog Timer operates in Non-Window mode
#pragma config FWDT_SWDTMPS = PS1024    //Sleep Mode Watchdog Timer Post Scaler select bits->1:1024
#pragma config FWDT_RWDTPS = PS1024    //Run Mode Watchdog Timer Post Scaler select bits->1:1024
#pragma config FWDT_WDTWIN = WIN25    //Watchdog Timer Window Select bits->WDT Window is 25% of WDT period
#pragma config FWDT_WDTEN = SW    //Watchdog Timer Enable bit->WDT is controlled by software, use WDTCON.ON bit
#pragma config FWDT_WDTRSTEN = ON    //Watchdog Timer Reset Enable bit->WDT Event Generates a Reset
#pragma config FWDT_WDTNVMSTL = ON    //WDT Stall During NVM Operation->Stall WDT During NVM Operation

#pragma message("This generated MCC Melody content with device json version 5.13.8 is most compatible with dsPIC33AK-MP_DFP v1.3.184.")

#endif
/**
 End of File
*/