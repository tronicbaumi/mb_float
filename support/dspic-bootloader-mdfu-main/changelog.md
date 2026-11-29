# dsPIC Bootloader MDFU v1.4.1
### Release Highlights
* Bug fixes. 

### Features Added\Updated
* Fixed an issue in mdfu_boot_demo_multi_partition.c where the update did not explicitly fail when the executable partition copy failed.
* Fixed an issue where an out-of-range entry length in the manifest could cause an out-of-bounds memory read.
* Fixed an issue where the #error for minimum compiler support may not appear.

# dsPIC Bootloader MDFU v1.4.0
### Release Highlights
* Documentation updates, wolfSSL update, and two new demo releases.

### Features Added\Updated
* Initial release of "dsPIC33AK512MPS512 Single Image CRC UART Boot Demo".
* Initial release of "dsPIC33AK512MPS512 Multi-Image CRC Live Download Dual Partition UART Boot Demo".
* Moved the ML-DSA Hardware Acceleration Performance and ML-DSA Implementation Notes sections to the Introduction at the top of the README for the "dsPIC33A Multi-Image PQC ECDSA Hybrid UART Boot Demo" on:
  * dsPIC33AK256MPS306
  * dsPIC33AK512MPS512
* Updated the wolfSSL files to wolfSSL version 5.9.1.
* Added compatibility for C++.
* Improved security handling for cases where the IRT DONE bit fails to be set.
* Reorganized the mdfu files.
* Normalized line endings in the postBuild and preBuild scripts.
* Increased the clock frequency in the "dsPIC33AK256MPS306 Multi-Image PQC ECDSA Hybrid UART Boot Demo".
* Added a legal disclaimer to the Python, batch, and shell scripts.
* Removed a duplicate warning from the "dsPIC33AK128MC106 Single Image CRC UART Boot Demo".
* Renamed partition definitions in mdfu_config.h in the "dsPIC33A Multi-Image ECDSA UART Boot Demo", "dsPIC33A Multi-Image ECDSA CAN Boot Demo", "dsPIC33AK256MPS306 Multi-Image PQC ECDSA Hybrid UART Boot Demo", and "dsPIC33AK512MPS512 Multi-Image PQC ECDSA Hybrid UART Boot Demo".
* Fixed a bug where transfer-related commands were allowed outside of a file transfer session in the "dsPIC33AK128MC106 Single Image CRC UART Boot Demo", "dsPIC33A Multi-Image ECDSA UART Boot Demo", "dsPIC33A Multi-Image ECDSA CAN Boot Demo", "dsPIC33AK256MPS306 Multi-Image PQC ECDSA Hybrid UART Boot Demo", and "dsPIC33AK512MPS512 Multi-Image PQC ECDSA Hybrid UART Boot Demo".
* Removed incorrect include paths from the nbproject files in the "dsPIC33AK512MPS512 Single Image CRC UART Boot Demo", "dsPIC33AK256MPS306 Multi-Image PQC ECDSA Hybrid UART Boot Demo", "dsPIC33AK512MPS512 Multi-Image PQC ECDSA Hybrid UART Boot Demo", and "dsPIC33A Multi-Image ECDSA UART Boot Demo".
* Updated function pointers to const in all structs where applicable.
* Removed mdfu_firmware_update.c/.h from the "dsPIC33AK128MC106 Single Image CRC UART Boot Demo", "dsPIC33A Multi-Image ECDSA UART Boot Demo", "dsPIC33A Multi-Image ECDSA CAN Boot Demo", "dsPIC33AK256MPS306 Multi-Image PQC ECDSA Hybrid UART Boot Demo", and "dsPIC33AK512MPS512 Multi-Image PQC ECDSA Hybrid UART Boot Demo", and abstracted the memory operations using the existing partition interfaces.
* Added a compiler check to all demos to enforce a minimum XC-DSC compiler version of 3.20.
* Fixed incorrect address definitions in the address macros of the linker files for the "dsPIC33AK128MC106 Single Image CRC UART Boot Demo", "dsPIC33A Multi-Image ECDSA UART Boot Demo", "dsPIC33A Multi-Image ECDSA CAN Boot Demo", "dsPIC33AK256MPS306 Multi-Image PQC ECDSA Hybrid UART Boot Demo", and "dsPIC33AK512MPS512 Multi-Image PQC ECDSA Hybrid UART Boot Demo".
* Minor linker file clean-up to remove the XC-DSC < 3.20 contingency.
* Fixed an issue in the "dsPIC33AK128MC106 Single Image CRC UART Boot Demo" where the result of the VerifyHeader() call was stored in a bool instead of the MDFU_VERIFY_CODE enum it returns.
* Added a yellow key generation warning within app.X to the "dsPIC33A Multi-Image ECDSA UART Boot Demo", "dsPIC33A Multi-Image ECDSA CAN Boot Demo", "dsPIC33AK256MPS306 Multi-Image PQC ECDSA Hybrid UART Boot Demo", and "dsPIC33AK512MPS512 Multi-Image PQC ECDSA Hybrid UART Boot Demo".
* Minor documentation refactoring.
* Update XC-DSC and DFP versions to latest. 

### Known Issues
* The `#error` diagnostic that reports an unsupported XC-DSC compiler version (< 3.20) may not be shown if the build fails first on an unrelated error, depending on file build order. If a project fails to build with XC-DSC earlier than version 3.20, upgrading to XC-DSC 3.20 or later resolves the underlying issue regardless of whether this message is shown.

# dsPIC Bootloader MDFU v1.3.0
### Release Highlights
* CAM demo version update, new device support, and bug fixes.

### Features Added\Updated
* Update all CAM demos to version 1.4
* Add support for dsPIC33AK256MPS308 in PQC/ECDSA hybrid secure boot demo with hardware PQC acceleration.
* Fixed MCC configuration bit settings in the "dsPIC33A Multi-Image PQC ECDSA Hybrid UART Boot Demo" for dsPIC33AK512MPS512 to match those used in the project.
* Fixed address length of program memory region in "dsPIC33A Single Image CRC UART Boot Demo" for dsPIC33AK128MC106.

# dsPIC Bootloader MDFU v1.2.0
### Release Highlights

* Bug fixes.

### Features Added\Updated

* Addressed an error in signing_tool.py for "dsPIC33A Multi-Image ECDSA UART Boot Demo" and "dsPIC33A Multi-Image ECDSA CAN Boot Demo", where hashes beginning with 0x00 could result in signing failures.
* Removed extra main.c in "dsPIC33A Single Image CRC UART Boot Demo".
* Fixed MISRA violations in "dsPIC33A Multi-Image PQC ECDSA Hybrid UART Boot Demo".

# dsPIC Bootloader MDFU v1.1.0
### Release Highlights

* Initial release of the PQC ECDSA Hybrid UART Boot Demo, plus shared file updates and bug fixes across existing demos.

### Features Added\Updated

* Initial Release of "dsPIC33A Multi-Image PQC ECDSA Hybrid UART Boot Demo". Refer to the README.md for a summary and execution procedure. 
* Updated shared files and scripts in "dsPIC33A Single Image CRC UART Boot Demo", "dsPIC33A Multi-Image ECDSA UART Boot Demo", and "dsPIC33A Multi-Image ECDSA CAN Boot Demo" to match updates made in "dsPIC33A Multi-Image PQC ECDSA Hybrid UART Boot Demo". 
* Updated Crypto Accelerator Module to v1.3 in "dsPIC33A Multi-Image ECDSA UART Boot Demo" and "dsPIC33A Multi-Image ECDSA CAN Boot Demo".
* Resolved an issue in all demos where a DEBUG build would cause the device to lock up when not running in a debug session.
* Corrected script errors in both demos by eliminating the use of direct calls to Python scripts.

# dsPIC Bootloader MDFU v1.0.0
### Release Highlights

* Initial release of three UART and CAN boot demos.

### Features Added\Updated

* Addition of "dsPIC33A Single Image CRC UART Boot Demo" and "dsPIC33A Multi-Image ECDSA UART Boot Demo" to the dsPIC Bootloader MDFU repository.
* Initial Release of "dsPIC33A Multi-Image ECDSA CAN Boot Demo". Refer to the README.md for a summary and execution procedure. 

