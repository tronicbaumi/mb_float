<picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/microchip_logo_white_red.png">
	<source media="(prefers-color-scheme: light)" srcset="images/microchip_logo_black_red.png">
    <img alt="Microchip Logo." src="images/microchip_logo_black_red.png">
</picture>

# dsPIC33A Multi-Image CRC Live Download Dual Partition UART Boot Demo

---

**NOTE: THIS DEMO IS AN ENGINEERING RELEASE TO DEMONSTRATE dsPIC33A BOOTLOADER FUNCTIONALITY AND SHOULD BE USED FOR REFERENCE ONLY. THIS CODE IS NOT INTENDED FOR USE IN PRODUCTION.**

---

![Board picture](./images/board.jpg)<br>
_Figure 1. - dsPIC33A Curiosity Platform Development Board_<br><br>

![DIM picture](./images/dim.jpg)<br>
_Figure 2. - dsPIC33AK512MPS512 Curiosity GP DIM_<br><br>

## Introduction
The associated bootloader and application projects demonstrate the following:
* Firmware update via UART using the Microchip Device Firmware Update (MDFU) protocol.
* Application verification checking using a 32-bit CRC-32Q signature. Note that this "signature" is a CRC-based integrity check, not a cryptographic signature. See [Executable Header](#executable-header) below.
* Live firmware download while the application continues to run, using the dsPIC33AK512MPS512 dual boot partition hardware.
* A FreeRTOS™-based application that services the firmware update transport, a console menu, and an ADC reading concurrently.

Unlike single partition demos, this demo uses two independent, physical flash partitions (Partition 1 and Partition 2). The NVM Controller memory-maps the active partition at 0x800000 and the inactive partition at 0xC00000 at the same time. 

In both single- and dual-partition designs, the executable and download images are logically separate, so writing a new image never means erasing or disturbing the code currently executing. What two independent physical partitions add is concurrency: because the active and inactive partitions are simultaneously accessible, the application running out of the active partition (0x800000) can write a new image into the inactive partition (0xC00000) while continuing to run, without the MDFU transport needing to block interrupts or higher-priority application code. This lets a firmware update run entirely in the background, at a lower priority than the rest of the application, rather than needing to pause application execution until the transfer completes. 

Once the new image is written and verified, the device is reset and the NVM Controller boots from whichever partition has the lower valid boot sequence number, per the datasheet's dual boot mode.

## Related Documentation
* [dsPIC33AK512MPS512 DIM (EV80L65A)](https://www.microchip.com/en-us/development-tool/ev80l65a)
* [dsPIC33 Curiosity Platform Development Board (EV74H48A)](https://www.microchip.com/en-us/development-tool/ev74h48a)
* [MDFU Protocol](http://www.microchip.com/DS50003743)

## Tools

### Software
* The unzipped example project files: boot/partition1.X, boot/partition2.X, and app/app.X
* [MPLAB® X IDE v6.35 or later](https://www.microchip.com/en-us/tools-resources/develop/mplab-x-ide)
* [MPLAB XC-DSC v4.00 or later](https://www.microchip.com/en-us/tools-resources/develop/mplab-xc-compilers/xc-dsc)
* dsPIC33AK-MP_DFP (Device Family Pack) 1.5.269 or later
* [Python 3.9 or greater](https://www.python.org/)
* [pymdfu Python package](https://pypi.org/project/pymdfu/) **NOTE**: The commands may change depending on the version used. See the [pymdfu release history](https://pypi.org/project/pymdfu/#history) for details
* [TeraTerm](https://teratermproject.github.io/index-en.html) (or a similar terminal emulator), used to view the application's console menu over UART2

### Hardware
* [dsPIC33AK512MPS512 DIM (EV80L65A)](https://www.microchip.com/en-us/development-tool/ev80l65a)
* [dsPIC33A Curiosity Platform Development Board (EV74H48A)](https://www.microchip.com/en-us/development-tool/ev74h48a)
* A USB-Type C cable (for powering the board)

## Project Layout
This demo is organized differently from the other demos in this repository because of the dual boot partition hardware feature it uses:

* `boot/partition1.X` - The bootloader project. It contains all of the bootloader source code (main.c, bsp, mcc_generated_files, mdfu) and is configured as Partition 1.
* `boot/partition2.X` - A second bootloader project that references the same source files as `boot/partition1.X` (see the `itemPath` entries in its project configuration) and is configured as Partition 2. `boot/partition2.X` is added as a loadable project of `boot/partition1.X`, so building and programming `boot/partition1.X` produces and programs a single combined image containing an identical copy of the bootloader in both Partition 1 and Partition 2.
* `app/app.X` - The application project. It contains the FreeRTOS scheduler, the console menu and potentiometer tasks, and the MDFU command processing task that services firmware updates while the application runs.

## Running the Demo

### Hardware Setup
1. Insert the dsPIC33AK512MPS512 Curiosity GP Dim into the dsPIC33A Curiosity DIM Connector.
2. Connect the USB-C cable to connector J24 of the Development Board to the host computer.

### Programming the Bootloader
1. Open the `boot/partition1.X` project in MPLAB X.
2. Press the "Make and Program" button on the top bar.<br>
    ![Make and Program Device](./images/makeAndProgram.jpg)<br>
    _Figure 3. - "Make and Program" button in MPLAB X_<br>
3. Select the appropriate programmer if prompted. The bootloader project should compile and program successfully. LED0 should turn on to indicate the board is running the bootloader.

**NOTE**: Because `boot/partition2.X` is configured as a loadable project of `boot/partition1.X`, MPLAB X automatically builds `boot/partition2.X` and combines its output with `boot/partition1.X` into a single .hex file that is programmed to the device. Both physical partitions are programmed with an identical copy of the bootloader in this single step; `boot/partition2.X` does not need to be opened or programmed separately.

### Building/Compiling the Application
1. Open the `app/app.X` project in MPLAB X.
2. Click the dropdown arrow next to the "Clean and Build Project" button on the top bar and select "Clean and Build Main Project".<br>
    ![Clean and Build](./images/cleanAndBuild.jpg)<br>
    _Figure 4. - "Clean and Build Project" button in MPLAB X_<br>

    This will compile the project and run the post build step as defined under "Project Properties" within the "Building" tab:<br>
    ![Project Properties](./images/projectProperties.jpg)<br>
    _Figure 5. - Project properties_<br>

    ![Post Build Step](./images/postBuildStep.jpg)<br>
    _Figure 6. - Postbuild steps_<br>

    The postBuild.bat/.sh script ran in this step can be found in `app/app.X/mdfu`.
    <br>**NOTE**: If "Clean and Build for Debugging" is selected instead, a new .hex and associated .bin file will not be generated and the upgrade will not complete properly.</br>

### Application Post Build Details
The primary purpose of postBuild.bat/.sh is to calculate the CRC value of the executable image and the executable header, and to generate the resulting .bin file used to transfer a new executable image to the target device via MDFU. The script uses Hexmate, an application included with MPLAB X IDE 6.25 and the MPLAB XC8 Compiler, to merge, reformat, and insert data into hex files. Additional information and help docs for Hexmate can be found in the XC8 installation location on your PC under "docs". For example, "Program Files --> Microchip --> xc8 --> v3.00 --> docs".

The commands ran in the postBuild.bat/.sh script are described below:
1. The first command takes the executable image ("app.X --> dist --> default --> production --> app.X.production.hex") and fills all unspecified memory locations in the executable space [0x807000 - 0x83EFFF] with the value 0x00 using the Hexmate "-FILL" option. This ensures the resulting CRC hash value is accurate and no garbage values are included that may corrupt the CRC. The Hexmate "-CK" option is then used to calculate the CRC hash of the executable space [0x807080 - 0x83EFFF] and places this value in the MDFU_PARTITION_HEADER_INTEGRITY location designated by the executable header. See the Application Header section below for more details. The resulting .hex file is output as the original executable image.
    ```
    hexmate r0-FFFFFFFF,"%projectDir%\%imageDir%\%imageName%" -O"%projectDir%\%imageDir%\%imageName%" -FILL=w1:0x00@0x807000:0x83EFFF +-CK=807080-83EFFF@807018w-4g5p814141AB
    ```
2. The second command is the same as the first command, except now the Hexmate options run over the executable header space [0x807004 - 0x80707F]. Unspecified memory locations in the header space (including the location where the header verification value is stored) are filled with 0x00 for accurate CRC hashing using the "-FILL" option. The "-CK" option is then used to calculate the CRC hash value of the header [0x807004 - 0x80707F]. This value is placed in the location designated for the header verification (0x807000).
    ```
    hexmate r0-FFFFFFFF,"%projectDir%\%imageDir%\%imageName%" -O"%projectDir%\%imageDir%\%imageName%" -FILL=w1:0x00@0x807000:0x83EFFF +-CK=807004-80707F@807000w-4g5p814141AB
    ```
3. The third command shifts the executable image to address 0 so that only the executable image is included in the final .hex and .bin file that will be transferred by the MDFU host. The Hexmate shift option shifts the executable space, including the header and header verification location [0x807000 - 0x83EFFF], by -0x807000.
    ```
    hexmate r807000-83EFFFs-807000,"%projectDir%\%imageDir%\%imageName%" -O"%projectDir%\%imageDir%\bin.hex"
    ```
4. The fourth and final step creates a .bin file from the bin.hex file created in Step 3, using the Hexmate options "-I ihex -O binary", producing "app.X.production.bin".
    ```
    %OBJ_CPY% -I ihex -O binary "%projectDir%\%imageDir%\bin.hex" "%projectDir%\%imageDir%\app.X.production.bin"
    ```

### Programming the Application
1. Once the application project has been built, open a command terminal from the root of the app.X project file.
2. In the command terminal, enter the following command to begin the firmware update:<br>
    ```
     pymdfu update --tool serial --image dist/default/production/app.X.production.bin --port COMXX --baudrate 460800
    ```
    <br>**NOTE**: Replace "COMXX" with the correct communication port used in your setup. For example:</br>
    ```
     pymdfu update --tool serial --image dist/default/production/app.X.production.bin --port COM12 --baudrate 460800
    ```

    This command calls the pymdfu Python package to update the application using the Microchip Device Firmware Update (MDFU) protocol and the .bin file created in [Application Post Build Details](#application-post-build-details).
    **NOTE**: For a more verbose output detailing the packets being transferred, "--verbose debug" can be added to the command above. Additional details on the pymdfu command usage can be found [here](https://pypi.org/project/pymdfu/).

    Because this is the first update after programming the bootloader, the device does not yet contain a valid image in either partition and will still be running in firmware update mode; this first transfer behaves like a normal MDFU update. LED0 will be on while the device is in this mode.

3. Once the transfer completes, the executable will be verified and, if valid, launched automatically. Open a terminal application, such as TeraTerm, on the COM port associated with the board's second UART, configured for 460800 baud, 8 data bits, no parity, and 1 stop bit, to view the console menu (see [Application Example Behavior](#application-example-behavior) below).

### Application Example Behavior
When the app.X firmware image transfer is complete and the executable starts, it behaves as follows:
* A console menu is printed over UART2, showing:
  * The running firmware version.
  * The partition (1 or 2) that is currently active.
  * The current boot sequence number stored at 0x83FFF0, and whether it is valid.
  * A live potentiometer reading, refreshed twice per second.
  * A notice when a newer, verified firmware image is waiting in the inactive partition.
* LED7 blinks, driven by the FreeRTOS potentiometer task.

### Creating a Firmware Update
In order to build a new firmware image intended to be delivered as an update, update two values in `application_header.c`:
1. `.version.value`, in the `0x00MMmmpp` format described in [Executable Header](#executable-header) below. This value is used only for display purposes (see [Application Example Behavior](#application-example-behavior) above); it is not considered when deciding whether a newly-downloaded image is authorized to run.
2. `MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER_VALUE`, which must be incremented so the new image is recognized as newer than the one currently running. The bootloader compares this value (via the `MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER` header item, see [Executable Header](#executable-header) below) between the download and executable partitions' headers to decide whether a newly-downloaded image is authorized to run. The image is always downloaded and written to the download partition regardless of this comparison; only whether it is subsequently authorized to run depends on the download partition's counter being strictly greater than the executable partition's. If this value is not incremented, the transfer will still complete and the image will still be written to the download partition, but the console will not report the update as available, and the image will not be authorized to run, even though its version number and CRC are valid.

Rebuild the project after updating these values, then open a command terminal from the root of the app.X project and issue the same `pymdfu update` command shown in [Programming the Application](#programming-the-application), pointing to the newly built app.X.production.bin.

For this demo, this counter is the determining factor in whether a newly-downloaded image is authorized to run. For this reason it is critical that each image:
 * Increment the counter. It must always be non-zero, strictly greater than the previous release's value, and below 0x1000.
 * Never reuse a counter value.

NOTE: Because there is a max counter value of 0xFFF, it is recommended to increment the anti-rollback monotonic counter release builds only. If development builds need to be included, it is recommended to add a new field into the application header for that use.

The anti-rollback counter is distinct from the Boot Sequence Number (BTSEQn) described in [Boot Sequence Numbers](#boot-sequence-numbers), which is what the NVM Controller hardware actually reads at reset to decide which partition to boot. The BTSEQn value is set independently but derived from the anti-rollback monotonic counter. 

### Performing a Live Download
Unlike the other demos in this repository, a firmware update can be started while the application is already running.

1. Starting from a fully rebuilt application with an incremented anti-rollback monotonic counter as outlined in the section [Creating a Firmware Update](#creating-a-firmware-update), open a command terminal from the root of the app.X project and issue the same `pymdfu update` command shown in [Programming the Application](#programming-the-application), pointing to the newly built app.X.production.bin.
2. While the transfer is in progress, the application keeps running normally: the console menu keeps updating, the potentiometer task keeps sampling, and LED7 keeps blinking. The image is written into the inactive partition, which is mapped at 0xC00000 and is not used for execution, so it does not interfere with the code executing out of the active partition at 0x800000.
3. When the transfer completes, MDFU verifies the CRC of the new image. If it is valid, the console prints "Firmware update available" along with the new version number, and instructs the user to reset the device.
4. On the next reset, the bootloader compares the boot sequence numbers of both partitions (see [Boot Sequence Numbers](#boot-sequence-numbers) below) and boots from the newly-downloaded, lower-numbered partition.

### Bootloader Re-Entry
If a reset occurs while a transfer is incomplete, or if the active partition fails verification, the bootloader automatically falls back into firmware update mode. Because both partitions start out blank when the bootloader is programmed, the very first update after programming the bootloader is also handled automatically through this same recovery path.

## Implementation Details
In this demo there are is a 1st stage boot loader with firmware update capability defined in an immutable root of trust (IRT) flash protection region. There is a 2nd stage boot loader that does firmware update and image verification in the application region of memory. The 2nd stage boot loader is not allowed to activate the new image. Only the 1st stage bootloader is allowed to activate a new image.

As discussed above, the device is divided by hardware into two physical partitions. Each partition has a 1st stage IRT bootloader and a 2nd stage application region of memory. It is important to understand the differences in these two boot loaders to understand the impact on the system.

The first stage boot loader always targets the active partition for firmware updates. The primary function of this boot loader is for first time image loading and for device recovery. Normal firmware updates would use the 2nd stage bootloader for loading new firmware images. If a new image has communication issues and is unable to successfully complete a firmware update, then that might leave the back-up/download image in the inactive partition incomplete and the primary image unable to complete an update. In this case, it is the current image that needs replacement in the recovery. The first stage bootloader had write permissions to both physical partitions so it can do this update.

The second stage boot loader is the normal use case. Each update will ping-pong between partitions. Before handing control over to the application, the 1st stage bootloader locks permissions to the application memory to prevent the application from self writing to its own memory and to prevent execution from the inactive panel until the next reset.

![Firmware Update Targets](./images/partition_update_targets.png)<br>
_Figure 7. - Firmware Update Targets_<br><br>

### Boot Sequence Numbers
The dsPIC33AK512MPS512 NVM Controller determines which physical partition to map at 0x800000 (and, therefore, which image it will boot into) after a reset by reading the Boot Sequence Number (BTSEQn) stored in the last 128-bit word of each partition (0x83FFF0 for the active-window partition, 0xC3FFF0 for the inactive-window partition), laid out as shown below:<br>
![Boot Sequence Number Word](./images/btseqWord.png)<br>
_Figure 8. - Boot Sequence Number Word_<br>

Per the datasheet:

* The sequence number is stored in two parts within the first 32-bit word: the value (BTSEQn) in bits `[11:0]` and its one's complement (IBTSEQn) in bits `[23:12]`. Bits `[31:24]` are reserved and must be 0, and the remaining three 32-bit words must also be 0.
* BTSEQn counts down starting from 0xFFE; the first image released uses 0xFFE, the next uses 0xFFD, and so on. Because IBTSEQn is the one's complement of BTSEQn, it counts up as BTSEQn counts down.
* A sequence number is invalid if BTSEQn `[11:0]` does not equal the one's complement of IBTSEQn `[23:12]`, if reading the word results in an ECC double error detected (DED) error, or if the word has never been programmed (all 1s/blank).
* On reset, the NVM Controller reads the sequence numbers from both partitions and maps the partition with the lower valid sequence number at 0x800000 (the active/executable window); the other partition is mapped at 0xC00000 (the inactive/download window). If a partition's sequence number is invalid, it is treated as the highest possible value (0xFFF) for this comparison, so a partition with a valid sequence number is always preferred over one with an invalid sequence number.
* If both partitions report the same valid sequence number, hardware selects Partition 1.
* The highest (i.e. first-used) sequence number is 0xFFE; the hardware evaluates 0xFFF, along with any other encoding that fails the checks above, as invalid.
* The datasheet describes a second mechanism, the `BOOTSWP` instruction, which can swap the active and inactive partitions without a reset (a "soft swap"). This demo does not use `BOOTSWP`; it relies exclusively on the reset-time sequence number comparison described above.

### Boot Swap Instruction
In this implementation, a reset is required for the 1st stage boot loader to verify and activate a new image. The boot sequence number is put in an IRT page so that the application can't activate a new image itself. Because we want to restrict the control of which image is run to the IRT boot loader, the BOOTSWP instruction should be disabled in both partitions to prevent an application from attempting to swap partitions. 

Additionally, the flash protection regions are configured by the bootloader so that the physical panel that is inactive on reset has execution permissions disabled, even after a swap instruction providing a second layer of defense.

### 1st Stage Boot and Recovery Flow
On every reset, the bootloader walks through up to four flows before either launching the executable or falling back to firmware update mode: New Image Activation, Boot, Firmware Update, and Recovery. Each flow reads and, where necessary, writes the BTSEQn word described above. These flows are implemented as states of a state machine in the boot demo (`mdfu_boot_demo_dual_partition.c`, shared by both `boot/partition1.X` and `boot/partition2.X`); each `BOOT_STATE_*` case referenced below corresponds to one of these states.

#### New Image Activation
Before attempting to boot, the bootloader checks whether the inactive (download) partition holds a newer image that has finished downloading but has not yet been activated (i.e. its own BTSEQn has not yet been written). This corresponds to the `BOOT_STATE_RESET` case:<br>
![New Image Activation Flow](./images/diagram_reset.png)<br>
_Figure 9. - New Image Activation Flow_<br><br>

* **Is BTSEQ(inactive) blank?** A blank BTSEQn does not necessarily mean the inactive partition is empty; a prior firmware update may have written and verified an image without yet committing its BTSEQn (see Firmware Update below). A blank BTSEQn proceeds directly to `verify(inactive)`.
* **BTSEQ(inactive) is valid?** If the BTSEQn is present but fails its own validity check (see [Boot Sequence Numbers](#boot-sequence-numbers) above), this indicates BTSEQn corruption rather than image corruption, and the bootloader hands off to Recovery.
* **BTSEQ == BTSEQ calculated from the header?** Compares the inactive partition's BTSEQn against the sequence number calculated using the anti-rollback monotonic counter in the header. See [Executable Header](#executable-header) below. If they match, the inactive partition's image was already fully activated on a previous boot and there is nothing new to do, so control passes to Boot. If they differ, the inactive partition holds an image whose activation has not been completed, and the bootloader proceeds to `verify(inactive)`.
* **Image is valid?** If the image fails verification, it is left inactive and the bootloader proceeds to Boot. If the image is valid, `activate(inactive)` commits its BTSEQn to match the header manifest, and the device resets so hardware can re-evaluate which partition to boot.

#### Boot
Once New Image Activation has completed (or determined there was nothing to activate), the bootloader validates the partition hardware selected as active. This corresponds to the `BOOT_STATE_BOOTING` case:<br>
![Boot Flow](./images/diagram_boot.png)<br>
_Figure 10. - Boot Flow_<br><br>

* **Is BTSEQ(active) blank?** An active partition with a blank BTSEQn has no committed image, so the bootloader proceeds to Firmware Update.
* **BTSEQ(active) is valid? / BTSEQ == BTSEQ calculated from the anti-rollback counter in the header?** An invalid BTSEQn, or one that disagrees with the active partition's own header manifest indicates the active partition's state cannot be trusted, and the bootloader hands off to Recovery. If both checks pass, the bootloader proceeds to `verify(active)`.
* **Image is valid?** If the active image fails verification despite a consistent BTSEQn, this is treated as image corruption and the bootloader hands off to Recovery. If valid, the bootloader locks both partitions and launches the executable image.

#### Firmware Update
Firmware Update loads a new image into the active partition over MDFU. This corresponds to the `BOOT_STATE_FIRMWARE_UPDATE_MODE` case:<br>
![Firmware Update Flow](./images/diagram_firmware_update.png)<br>
_Figure 11. - Firmware Update Flow_<br><br>

Unlike the other three flows, Firmware Update is the one that actually writes image data and loads the incoming image into the active partition over MDFU. In this demo, every terminal outcome of that transfer (success or failure) ends in an unconditional device reset. The "loop back to Firmware Update" and "lock partitions / run" arrows in the diagram are therefore both realized indirectly, through a full device reset and re-entry into New Image Activation/Boot on the next boot cycle, rather than as in-place transitions within this flow.

* **Load image (active) / verify(active):** The incoming image is written to the active partition via MDFU and verified. If verification fails, the device is reset. Since the active partition's BTSEQn is left untouched (still blank or invalid, which is why Firmware Update was entered in the first place), the next boot cycle's Boot flow routes back into Firmware Update, where the host can retry the transfer.

  **NOTE:** The active partition's BTSEQn cannot be erased before this point. If the system reset partway through the update with the BTSEQn already erased, there would be no valid BTSEQn to fall back on, and hardware could select the wrong partition on the next boot, resulting in an unintended rollback.

* **activate(active):** Once verified, the image's BTSEQn is committed to the active partition.
* **BTSEQ(active) == BTSEQ(inactive)?** After activation, the bootloader checks whether the active partition's newly-committed BTSEQn now equals the inactive partition's BTSEQn. A match means the inactive partition's image is now superseded and ambiguous for future boot-sequence comparisons, so `deactivate(inactive)` invalidates the inactive partition's BTSEQn. Either way, the device is reset; the locking of both partitions and launch of the new image happens on the following boot cycle, via the Boot flow above, not directly from within Firmware Update mode.

#### Recovery
Recovery is entered whenever a partition's BTSEQn or image cannot be trusted, from either the New Image Activation or Boot flows above:<br>
![Recovery Flow](./images/diagram_recovery.png)<br>
_Figure 12. - Recovery Flow_<br><br>

* **Analysis:** The demo performs no active analysis step here; the corrupted partition's image and BTSEQn are simply left untouched at this point rather than erased, which preserves the option for the developer to read back the corrupted image before it is potentially erased later in this flow. Only the BTSEQn word (never the image data) is ever at risk of being erased below.
* **Recovery authorized?** The bootloader determines whether recovery has been authorized. If not authorized, the bootloader hands off to Firmware Update and waits for a new image, preserving the corrupted partition for later analysis. If authorized, `deactivate(partition)` invalidates the corrupted partition's BTSEQn, and the device restarts so that the hardware can select the remaining valid partition.

## Executable Details

### Executable Memory Map
The executable consists of the CRC of the header, the header itself, the executable image (containing the IVT followed by the code), followed by the Boot Sequence Number word, as diagrammed below for both the active/executable and inactive/download partitions:<br>
![Executable Memory Map](./images/executableMemoryMap.png)<br>
_Figure 13. - Executable Memory Map_<br>

As shown above, the inactive-window (download) partition uses the identical layout as the active-window (executable) partition, offset by +0x400000 (e.g. 0x807000 becomes 0xC07000).

Within the executable image, the IVT occupies the first 0x1000 bytes (0x807080-0x808080), followed by the code (0x808080-0x83EFFF).

The BTSEQn word region (0x83F000-0x83FFFF) is reserved in its entirety for the NVM Controller's dual boot partition sequencing, but the actual 16-byte BTSEQn/IBTSEQn value only occupies the last 16 bytes of that region (0x83FFF0-0x83FFFF, as shown in the memory map above); the remaining bytes are unused/reserved.

**NOTE**: The executable header must end on an address modulo 0x40/IVTBASE must be 0x40 aligned. See the [dsPIC33AK512MPS512 datasheet](https://ww1.microchip.com/downloads/aemDocuments/documents/MCU16/ProductDocuments/DataSheets/dsPIC33AK512MPS512-Family-Data-Sheet-DS70005591.pdf), section "Interrupt Vector Base Address Register" for details.

### Interrupt Remapping
The dsPIC33A family of devices allows for interrupt remapping via the IVTBASE register. This register defines the base address of the interrupt vector table (the reset vector is the first entry in this table).

On a device reset, the IVTBASE is set to 0x800000, thus address 0x800000 holds the address of the first instruction that will be run on a device reset.

When transferring control from the bootloader to the executable application code region, the IVTBASE register must be updated to point to the new IVT location in the application. The application must also generate a new interrupt vector table for its use. Both of these operations are accomplished through the linker command option:

```
    --ivt=0x807080
```

This specifies that the compiler should define an IVT table at address 0x807080. It also instructs the C startup code to set the IVT base to this address. The IVT table occupies the first 0x1000 bytes of the executable image (0x807080-0x808080), so the application's code begins at 0x808080, as shown in the memory map above. For more information about this option and other features for IVT definition, please refer to the XC-DSC compiler/linker documentation. Refer to the device datasheet for alignment requirements for the IVTBASE register.

The above linker option is set in the app.X project properties under the linker options menu as seen below:

![Linker option for interrupt remapping](./images/ivt_linker_option.jpg)<br>
_Figure 14. - Linker option for interrupt remapping_<br>

### Executable Header
The executable header contains a TLV (type-length-value) list of 5 entries:

| Type Name                                            | Type Value   | Length (bytes)*                      | Value                         | Description                                                                                                           |
|------------------------------------------------------|--------------|--------------------------------------|-------------------------------|-----------------------------------------------------------------------------------------------------------------------|
| MDFU_PARTITION_HEADER_DATA_SIZE                      | 0x00000001UL | 4                                    | 0x00037F80                    | Number of bytes in the executable image                                                                               |
| MDFU_PARTITION_HEADER_VERSION_NUMBER                 | 0x00000002UL | 4                                    | 0x00010000                    | Value - 32-bit number in the format of 0x00MMmmpp where MM = major revision, mm = minor revision, pp = patch revision |
| MDFU_PARTITION_HEADER_INTEGRITY                      | 0x00000003UL | 4 (varies by verification algorithm) | Calculated by CRC algorithm** | The primary integrity check value for the code that must be verified before execution is allowed                      |
| MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER | 0x00000004UL | 4                                    | 0x00000001                    | The anti-rollback monotonic counter used to gate image installation (see below)                                       |
| MDFU_PARTITION_HEADER_END_OF_HEADER                  | 0x00000000UL | 0                                    | Empty                         | Empty. Used to indicate the end of the used header space has been reached                                             |

*The length field is stored as a 32-bit value (i.e. a length of 4 is stored as 0x00000004)<br>
**In the post build step, postBuild.bat/.sh calculates the MDFU_PARTITION_HEADER_INTEGRITY value, placing it in the appropriate location as defined by the header (0x807018).

`MDFU_PARTITION_HEADER_ANTIROLLBACK_MONOTONIC_COUNTER` is written by the developer in `application_header.c` at build time. The bootloader reads this value directly out of the download and executable partitions' headers and compares them. The image is always downloaded and written to the download partition regardless of this comparison. A newly-downloaded image is only authorized to run if its counter is strictly greater than the currently-running image's counter. Increment this value for each new image released. It must always be non-zero and must never be reused. See [Creating a Firmware Update](#creating-a-firmware-update) above for details.

This header item is distinct from the Boot Sequence Number (BTSEQn) that the bootloader writes to the target partition's flash-resident activation data once an image is verified and activated. See [Boot Sequence Numbers](#boot-sequence-numbers) above for the encoding of that value.

## Linker File, Project Properties, and MCC Library Modifications
The linker files (p33AK512MPS512.gld) as well as a handful of project properties and library files in `boot/partition1.X` and `app/app.X` have been modified for this project. The following sections contain descriptions of those changes and considerations to make when porting this demo to another device within the dsPIC33A family that supports dual boot partitioning.

### Linker File Modifications
The linker files for `boot/partition1.X` and `app/app.X` can be found in the root directory of each respective project and are both named "p33AK512MPS512.gld". For comparison, the default linker files can be found where the XC-DSC compiler was installed. Typically this will be under `C:\Users\XXXXX\.mchp_packs\Microchip\dsPIC33AK-MP_DFP\X.X.XXX\xc16\support\dsPIC33A\gld`.

This device's default linker file already contains the memory regions needed for dual boot partitioning, selected with the `__DUAL_PARTITION` preprocessor macro (defined automatically by MPLAB X when the "Dual Boot Partition" project property is set). If porting this demo over to another dsPIC33A device that supports dual boot partitioning, it is recommended that the device's default .gld file be used as-is, with the memory region lengths adjusted similar to how they have been adjusted in this demo. If the address values in the linker file are updated, ensure the associated values in mdfu_config.h are changed accordingly in both `boot/partition1.X` and `app/app.X`. Similarly, the values in postBuild.bat/.sh will need to be updated to reflect the changes made. See [Application Post Build Details](#application-post-build-details) above for postBuild script details.

#### Bootloader (boot/partition1.X, shared with boot/partition2.X)
##### Memory Regions
* `reset`: 0x800000, length 0x4. Reset vector.
* `ivt`: 0x800004, length 0xFFC. The bootloader's own interrupt vector table.
* `program (xr)`: 0x801000, length 0x5FE0. This is the bootloader region.
* `irt_buffer`: 0x806FE0, length 0x20. The datasheet advises that the IRT should not fetch memory from a non-IRT section before the DONE bit is set. To achieve this, it recommends placing at least a 32-byte buffer between the executable IRT section and any executable non-IRT sections.
* `executable_header_crc`: 0x807000, length 0x4.
* `executable_header`: 0x807004, length 0x7C.
* `executable_data`: 0x807080, length 0x37F80. Holds the executable's IVT and code, but is never populated by the bootloader itself; it exists in this linker file only so the boot region and the executable region do not overlap.
* `activation_data`: 0x83F000, length 0x1000. Reserves the last 0x1000 of the partition for the BTSEQn word read by the NVM Controller for dual boot partition sequencing.

##### Memory Region Definitions
* `__IVT_BASE` is set to `ORIGIN(ivt)` (0x800004), used to define the bootloader's interrupt vector table.

#### Application (app/app.X)
##### Memory Regions
* `reset`: 0x800000, length 0x4, and `boot_ivt`: 0x800004, length 0xFFC, and `bootloader`: 0x801000, length 0x5FE0. These three regions are reserved so the linker does not place any application code or data in the address range used by the bootloader; the application does not populate them.
* `irt_buffer`: 0x806FE0, length 0x20. Reserved for the same reason described above under the bootloader.
* `executable_header_crc`: 0x807000, length 0x4, and `executable_header`: 0x807004, length 0x7C. Same origins/lengths as the bootloader, describing the active-window (0x800000) partition's header.
* `app_reset`: 0x807080, length 0x4, and `ivt`: 0x807084, length 0xFFC. The application's own reset vector and interrupt vector table.
* `program (xr)`: 0x808080, length 0x36F80. The application's code.
* `activation_data (xr)`: 0x83F000, length 0x1000. Reserves the last 0x1000 of the partition for the BTSEQn word.

**NOTE**: The inactive-window (download) partition at 0xC00000 has no corresponding named regions in this linker file. Because no code is ever executed out of the download partition, the application does not need the linker to reserve space for it; it is written and read directly through the flash driver at the addresses defined by the `MDFU_CONFIG_DOWNLOAD_*` macros in `mdfu_config.h`.

##### Memory Region Definitions
* `__APP_RESET` is set to `ORIGIN(app_reset)` (0x807080).
* `__CODE_BASE`/`__CODE_LENGTH` are set to `ORIGIN(program)`/`LENGTH(program)` (0x808080/0x36F80).
* `__IVT_BASE` is set to `ORIGIN(ivt)` (0x807084).

### Project Properties Modifications

#### Bootloader
* `boot/partition1.X` has the MPLAB X **Dual Boot Partition** project property set to Partition 1, and the compiler macro `PARTITION_1` defined.
* `boot/partition1.X` has `boot/partition2.X` added as a loadable/companion project, so a single "Make and Program" produces a combined image containing both partitions.
* `boot/partition2.X` has the **Dual Boot Partition** project property set to Partition 2, the compiler macro `PARTITION_2` defined, and its source file list is composed entirely of relative references (`../partition1.X/...`) into `boot/partition1.X`, so there is only one copy of the bootloader source to maintain.

#### Application
* `app/app.X` has the **Dual Boot Partition** project property set to Partition 1. This only affects how the compiler reserves internal linker symbols for the partition-aware regions; it does not restrict the application to running from Partition 1, since the executable/download partition addressing (0x800000-window vs 0xC00000-window) is always relative to which partition is currently active, not to a fixed physical partition.
* A post build step was added under Project Properties --> Building --> Execute this line after build. This box should be checked and the following should be added if porting this to a new project:
    ```
    .${_/_}mdfu${_/_}postBuild$(ShExtension) $(MP_CC_DIR) ${ProjectDir} ${ImageDir} ${ImageName} ${IsDebug}
    ```
    This command runs the postBuild.bat/.sh script, which generates the .bin file for the executable image update.
* Under Project Properties --> XC-DSC --> xc-dsc-ld, in the "Additional options" box, the option "--ivt=0x807080" was added. This address may need to be adjusted if using a different device or partition layout.

### MCC Library Modifications
If porting to another dsPIC33A device, the MCC generated files will need to be regenerated to work with the device's specific configurations. The following libraries within MCC need to be added/modified and generated:

#### Bootloader
* Flash (Manually add to the project)
* UART (Manually add to the project)
    * For this project, UART1 is used for MDFU protocol traffic, with the "Requested Baudrate" updated to 460800.
    * Within the Pin Grid View, select the UXTX and UXRX pins.
* Clock (Pre-Added under Project Resources. Changes here are optional)
    * Under "Phase-Locked Loop 1", toggle "Enable PLL" on.
    * Under "System Clock (Clock Generator 1)" --> "Clock Source", select "PLL1 Out output" and toggle "Set Maximum System Frequency" on.

#### Application
* UART1 (MDFU protocol transport), configured the same as the bootloader's UART.
* UART2 (console/menu), used by `task_menu.c` for the interactive console and by `printf`/`stdio` redirection.
* ADC (used by `pot.c`/`task_pot.c` to sample the on-board potentiometer).
* FreeRTOS (added under `app.X/freertos`). Three tasks are created in `main.c`: `TASK_POT_Run` (samples the potentiometer), `TASK_MENU_Run` (drives the console over UART2), and `TASK_MDFU_Run` (polls `MDFU_BootDemoTasks()` once per millisecond to service the MDFU protocol over UART1). Because the MDFU task runs concurrently with the other application tasks, a firmware update can be received and written to the inactive partition without blocking the rest of the application.
* Clock (Pre-Added under Project Resources. Changes here are optional)
    * Same changes as noted above under the Bootloader section.

### Additional Project File Modifications
#### Bootloader and Application
* The demo utilizes the files within the bsp (board support package) folders for both boot/partition1.X and app/app.X to configure the board's LEDs and buttons. If porting to a different dsPIC33A device, the ports and pin numbers will need to be modified in the .c files therein. See the device's datasheet for pinout details.

## Device Configuration
This demo has some device configuration that is an important part of the solution. The dsPIC33A family of devices have a flexible flash programming security module, together with a hardware dual boot partition feature, that are both utilized in this demo. This section describes how they are configured and used. For more complete information, please refer to the device datasheet.

### Dual Boot Mode
The `FBOOT` configuration word's `BTMODE` bit is set to `DUAL`, placing the device in dual boot mode. In this mode, the NVM Controller memory-maps whichever physical partition has the lower valid boot sequence number at 0x800000 (the active window) and the other partition at 0xC00000 (the inactive window), as described in [Boot Sequence Numbers](#boot-sequence-numbers) above.

### General Description
In this demo we are creating four flash protection regions as shown in _Figure 15_ below:
* The bootloader region (0x800000-0x806FFF), applied identically to both partitions (`PSEL = BOTH`).
* The active-window executable region (0x807000-0x83EFFF), controlled by the protection region bound to whichever partition is currently active.
* The inactive-window download region (0xC07000-0xC3EFFF), controlled by the protection region bound to whichever partition is currently inactive.
* The activation data region (0x83F000-0x83FFFF for the active window, 0xC3F000-0xC3FFFF for the inactive window), applied identically to both partitions (`PSEL = BOTH`), holding the BTSEQn word.

![System Memory Map](./images/systemMemoryMap.png)<br>
_Figure 15. - System Memory Map_<br>

Depending on the mode of operation, we want these regions to have different configurations:
* For the bootloader region, on reset, we want this code to be executable, integrity checked, and write protected, in both partitions.
* For the active-window executable region, on reset, we want this code to be non-executable, integrity checked, and write protected, so that the bootloader must explicitly verify the image and enable execution before transferring control to it.
* For the inactive-window download region, we want it to be non-executable, integrity checked, and writable, so the application can write a new image while it runs.
* For the activation data region, we want write access limited to the bootloader and to the specific runtime helper functions responsible for advancing the boot sequence number.

### Bootloader Region Configuration
In this demo flash protection region 0 is used for the boot firmware (PR0), configured with `PSEL = BOTH` so the same protection settings apply to both physical partitions.

The boot region resides in address range 0x800000-0x806FFF (inclusive). This is configured via `FPR0ST_START = 0x000` and `FPR0END_END = 0x006`. *NOTE* - the PRnST and PRnEND registers are offset from 0x800000 and are page aligned (the lower bits are hardware restricted to force page alignment).

The boot region is configured to be executable, read enabled, write disabled, and of region type IRT (Immutable Root of Trust), since we don't want this region's permissions to change at runtime. By default, the region type bit is set to FIRMWARE, which allows for region locking/unlocking and permission updates; for the bootloader region, it is more secure to set this bit to IRT and disable the locking/unlocking mechanism entirely.

To ensure IRT execution is disabled, we set the IRTCTRL DONE bit before launching the executable. Additionally, the executing bootloader IRT partition must ensure that the non-IRT executable code is not prefetched before the DONE bit is set. The datasheet recommends adding at least a 32-byte buffer between the end of the IRT executable firmware and the start of the non-IRT executable firmware; this has been added in the linker file as the `irt_buffer` region.

NOTE - This configuration is used to facilitate ease of change/modification. The dsPIC33A has permanent configuration options that lock the boot region from any changes on reset and can't be unlocked or modified, even by reprogramming. Please see the [Production Concerns](#production-concerns) section below and the datasheet for additional information about these settings.

### Executable/Download Region Configuration
This demo uses two runtime-bound flash protection regions to represent the two logical partitions:

* Flash protection region 1 (PR1), configured with `PSEL = PANEL1`.
* Flash protection region 2 (PR2), configured with `PSEL = PANEL2`.

Both regions cover the same page range, 0x007-0x03E (address range 0x807000-0x83EFFF within their respective partition). On every reset, PR1 and PR2's `PSEL` settings are reprogrammed so that PR1 always binds to whichever physical partition is currently active and PR2 always binds to whichever is currently inactive. See [Partition Select (PSEL) Configuration](#partition-select-psel-configuration) below for details on how this reprogramming works. This means the application code always refers to "the executable partition" and "the download partition" without needing to know which physical partition it is currently running from.

On reset, both PR1 and PR2 default to non-executable, read enabled, write disabled, and region type FIRMWARE (allowing runtime lock/unlock via the PRxLOCK register). The bootloader and application change the mode of the `executable` and `download` partition objects at runtime, using the same `modeChange()` abstraction used by the other demos in this repository:

* When a new image is pending in the inactive partition and needs to be received, the download partition is set to read/write, non-executable.
* When the executable partition's image has been verified and is ready to run, it is set to executable, read enabled, and locked, and the download partition is set to read/write, locked, before control is transferred to the application.

### Partition Select (PSEL) Configuration
Each flash protection region's control register includes a partition select field, referred to as `PSEL`, that determines which physical partition (Partition 1, Partition 2, or both) the region's permission settings apply to. Setting `PSEL` to target both partitions applies the region's permissions identically regardless of which physical partition is active; setting `PSEL` to target a single partition binds the region's permissions to only that physical partition.

The original, device-configuration-time value of `PSEL` for each region is set in `config_bits.c`. This is the value `PSEL` holds on reset, before any runtime reprogramming described below takes place: PR0 (bootloader) and PR3 (activation data/BTSEQn) are configured with `PSEL = BOTH`, PR1 is configured with `PSEL = PANEL1`, and PR2 is configured with `PSEL = PANEL2`.

PR0 and PR3 are never reprogrammed at runtime, so their protection settings continue to apply identically to both physical partitions on every reset, regardless of which one is currently active.

PR1 and PR2, by contrast, represent logical roles rather than fixed physical partitions: PR1 is bound to the executable partition object, and its protection settings must always apply to whichever physical partition is currently active; PR2 is bound to the download partition object, and its protection settings must always apply to whichever physical partition is currently inactive. 

Because which physical partition is active can change from one reset to the next, `PartitionTargetsSet()` in `mdfu_boot_demo_dual_partition.c` reprograms `PSEL` for PR1 and PR2 on every reset, before any other partition operation occurs. It calls `PARTITION_ActiveGet()` and `PARTITION_InactiveGet()` to determine which physical partition the hardware currently reports as active and inactive, then calls `flashRegion1.partitionSet()` and `flashRegion2.partitionSet()` to update `PSEL` for PR1 and PR2 accordingly. If either call fails, the bootloader resets rather than continuing with a mismatched configuration.

Since this binding is refreshed on every reset, the rest of the bootloader (and, by extension, the application) can operate purely in terms of the logical executable and download partitions without needing to separately track which physical partition is currently active.

![PSEL Configuration](./images/pselConfiguration.png)<br>
_Figure 16. - PSEL Configurations_<br><br>

As shown in _Figure 16_ above, PR0 and PR3 keep `PSEL = BOTH` regardless of which partition is active. PR1 and PR2 swap which physical partition they target between the two states: when Partition 1 is active, PR1 targets Partition 1 (mapped at 0x800000) and PR2 targets Partition 2 (mapped at 0xC00000); when Partition 2 is active, these settings reverse.

### Activation Data (BTSEQn) Region Configuration
Flash protection region 3 (PR3) covers the last page of each partition (0x83F000-0x83FFFF for the active window, 0xC3F000-0xC3FFFF for the inactive window), configured with `PSEL = BOTH` and region type IRT. This protects the BTSEQn word from being erased or corrupted by anything other than the bootloader's own flash write/erase routines used to update/erase the boot sequence. Once an image has been verified, the bootloader calculates the BTSEQn value from that image's own header's anti-rollback monotonic counter (the value the developer sets manually at build time, see [Executable Header](#executable-header) above) and writes it into the protected BTSEQn location.

### Production Concerns
This demo is meant to be a *non-permanent* example of boot loading on the dsPIC33A. This allows the user to program/erase the device to customize the example without locking their device into a specific configuration. As described above in the Bootloader Region Configuration section, the boot flash protection region is designated as Immutable Root of Trust (IRT). Unlike firmware regions, where the PRxLOCK register can be updated to lock/unlock/lock until reset, IRT regions are locked and cannot be unlocked. Although the IRT configuration provides some protection, it can be modified to a less secure setting, such as Firmware, which allows for unlocking when reprogrammed with the updated setting.

For production environments, a permanent boot region is often required. To create a fully secure boot Immutable Root of Trust, additional steps must be taken by the developer to ensure external and internal reprogramming and debugging of the IRT regions and configuration bits is permanently disabled. This can be achieved by configuring the User Configuration B (UCB) security and boot configuration bits to disable programming, writing, and erasing. This includes setting the FWPUCB (UCB Write Protection bits) and FEPUCB (UCB Page Erase Protection bits) Configuration Words to disable programming and erasing, or erasing only, respectively. Additionally the FIRT bit should be set to disable debugging and prevent reads of the IRT sections. These steps should be completed by the developer before transitioning to production.

Additionally, there are features to disable the programming/JTAG ports on the device, which should be configured to lock the configuration bit pages and secure the flash protection region configuration. These options are not enabled in the demo to allow for reuse of the development hardware but should be enabled for production purposes.

For additional details on UCB configuration, dual boot mode, and JTAG port enabled/disable settings, please refer to the datasheet.

## Acronyms
* IRT - Immutable Root of Trust. In general, the first location in memory run on a device that provides root of trust services for the system that is blocked from modification. On the dsPIC33A, there are flash configuration region options that allow for the creation of an IRT region of memory when propertly configured.

## Trademarks

MPLAB® is a registered trademark of Microchip Technology Inc. <br>
FreeRTOS™ is a trademark of Amazon Web Services, Inc. (AWS). <br>
<br>
All other trademarks are the property of their respective owner.
