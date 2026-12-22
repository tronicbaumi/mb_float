# hardware/ - board files and device builds

The firmware projects (`mb_float.X`, `bootloader.X` and the projects the MC tuner generates) are built for one board
and one device at a time. This folder has everything needed to switch between them. In the GUI the switch is the
**Hardware** tab, next to the motor data. On the command line it is `python MC_tuner/hardware.py`.

| board file (`boards/`) | board | DIM | status |
|---|---|---|---|
| `mclv-48v-300w_dspic33ak128mc106.yaml` | MCLV-48V-300W (EV18H47A) | dsPIC33AK128MC106 DIM (EV68M17A) | reference build, verified on the board |
| `mclv-48v-300w_dspic33ak512mc510.yaml` | MCLV-48V-300W (EV18H47A) | dsPIC33AK512MC510 DIM (EV67N21A) | builds; boot loader, X2Cscope and the ADC readings verified on the board; motor operation not yet tested |
| `ev31s56a_drone-12s-esc_dspic33ak128mc105.yaml` | Drone 12S ESC Reference Design (EV31S56A Rev 2b) | none (dsPIC33AK128MC105 on the board) | **for motorBench only**: no firmware build for this device, the Hardware tab lists it but cannot apply it; not tested on the board |

The Drone 12S ESC file was made from the schematic `../Schemantics.pdf`. It passes the motorBench 2.55 schema and the pin check
(`python MC_tuner/board_model.py check <file>`), but has not been imported into motorBench. Entries marked `ASSUMPTION` in the file
are not in the schematic and must be checked before running at power: continuous current (30 A placeholder), dead time, PWM
frequency range, comparator threshold and ADC sampling time.

## Board files

New board files can be written with the **Board editor** of the MC tuner (menu *Options > Board editor*; any dsPIC33A device,
see `../MC_tuner/README.md`, section 10d). Its device data is `devices_db/dspic33a.json`.

The board files use the motorBench(R) **custom board** format (YAML, schema of motorBench 2.55: identification,
characteristics, peripherals). Files exported from motorBench can be added in the Hardware tab. They are validated
against the schema of the installed motorBench (`~/.mcc/libraries/motorbench-*`). Without motorBench, only the main
parts are checked.

A custom file may change the **scaling and the limits only**. Its device must be one of the devices below, and its
pins and ADC channels must be those of that device's DIM on the MCLV-48V-300W. Any other pin mapping needs new MCC
drivers and is refused.

The values below are applied to the firmware:

| board file | firmware |
|---|---|
| `characteristics.current.phase.fullscale` | `MCF_BOARD_I_FULLSCALE` (`mcf/mcf_config.h`): current per ADC count, overcurrent trip range, CMP3 window |
| `characteristics.voltage.dcLink.fullscale` | `MCF_BOARD_V_FULLSCALE`: DC-link voltage per ADC count |
| `peripherals.adc.current.*.inverted` | `MCF_BOARD_I_SIGN` |
| `characteristics.pwm.deadTime.default` | `HAL_PARAM_DEADTIME_COUNTS` (`hal_params.h`, 5 ns counts) |
| DC-link minimum / maximum, current ratings | GUI limits (supply voltage, rated current, overcurrent trip) |

The harness mb_float.X runs its PWM at 20 kHz: if a board's range excludes 20 kHz, the file is refused; a different
default only gives a warning, and so do other duty-cycle limits. Generated projects take their PWM frequency from the export
table (2 ... 60 kHz, `MC_tuner/README.md` section 10); the export warns when it is outside the board's
`characteristics.pwm.frequency` range (the two MCLV-48V-300W files allow 2 ... 60 kHz). Time constants, sampling time and
temperature-sensor gain are carried for motorBench but are not used by mb_float.

## Devices (`devices/<device>/`)

`device.json` lists the device-specific files of each project. `mb_float/` and `bootloader/` hold the files
themselves, with the same paths as in the project. Applying a board does the following:

1. Copies these files into the project.
2. Replaces the linker script.
3. Sets the device (and an explicitly listed linker script) in the MPLAB VS Code project file `.vscode/<name>.mplab.json`.
   VS Code regenerates its CMake files from the changed project file on the next build.
4. Writes the board values.
5. Records the board in `hardware.json` in the project root.
6. Deletes the object files (`_build/`), so the next build compiles everything.

   The copied device files keep their old time stamps, so an incremental build would not recompile the shared sources. Objects compiled against the other device's header (interrupt-flag bit positions) would then be linked. That made the first dsPIC33AK512MC510 boot loader build (then still with MPLAB X's make) silent on the UART. The export does the same when it overwrites a project.

Switching back restores every file (`MC_tuner/test_hardware.py --build`). The generated projects copy the device
files from mb_float.X, so they always follow the hardware of the self-commissioning project. The export tab refuses
to generate a project while mb_float.X is built for a different board from the selected one.

Both devices use the same memory map:

- boot loader: 0x800000-0x805FFF
- application (MDFU executable region): 0x806000-0x81FFFF

Because the map is the same, the boot loader protocol, the MDFU image, its CRC range and `MC_tuner/boot_*.py` are
identical on both devices. The dsPIC33AK512MC510 has 512 KB of flash, of which the application uses at most
104 KB (38 KB today).

### dsPIC33AK512MC510: what differs from the dsPIC33AK128MC106 build

These are the device files. The application code and the motorBench HAL are shared:

- **ADC:** this device has a different ADC (ADnCHxCON1/CON2, 8 channels per ADC, 5 ADCs).
  - `adc/` is a driver with the API of the MCC motor-control ADC driver, generated by `tools/make_adc512.py`.
  - It uses three ADCs:
    - ADC1: IA (AD1AN0), VA, VB
    - ADC2: IB (AD2AN0), potentiometer, temperature, VC
    - ADC3: IBUS, IC_EXT, VBUS (AD3AN4)
  - The upper-divider reference channels used for gain calibration are AD1AN6 and AD2AN6.
  - The control interrupt is AD3CH2 (VBUS), defined as `MCAF_ADC_ISR_VECTOR`. The HAL takes the vector from there.
  - The ADC clock is 100 MHz (MCC default of this device).
- **PWM:** the MCC driver of this device, with the PCI, IOCON and EVT registers split in two. It carries the
  configuration of the dsPIC33AK128MC106 build:
  - PG1-PG3 center-aligned, complementary outputs
  - fault PCI from comparator 3 (PSS bit 30), latched
- **Comparator / op-amps:**
  - CMP3: the status bit is in DAC3CMP on this device; input CMP3A = OA3OUT.
  - Op-amps: there is no output-monitor bit.
- **Pins (DIM EV67N21A, DS70005553):**
  - LED1 RE2, LED2 RE3
  - buttons RA12 and RE1 (active low)
  - UART1 U1TX RC15/RP48 (PPS code 0x13, as in the MDFU demo for the dsPIC33AK512MPS512), U1RX RC14/RP47
  - QEI RD14/RD13/RD12
  - Hall connector J5 on RD4/RD5/RD6. `MCF_HALL_PORT` / `MCF_HALL_PIN_x` in `pins.h`; the Hall tab follows.
  - The test point moves to RC0 (DIM TP2), because RA1 is the PKoB clock PGC2 on this DIM.
- **Clock:** the same as the dsPIC33AK128MC106 build (system clock 199.69 MHz, PWM generator 5 at 200 MHz,
  UART 115200 / 460800 baud), except the ADC clock above.
- **Configuration bits:** the same settings, plus the fuses of the 512 KB family (`tools/cfgbits512.py`).
- **Linker scripts:** generated from the DFP 1.6.272 script (`tools/gld512.py`). The boot loader's explicit IVT
  is built from the compiler's vector names (`tools/ivt_gld.py`).
- **Boot loader flash driver:** taken from the Microchip MDFU demo for the dsPIC33AK512MPS512 (same family, same
  NVM controller).
- **Traps:** this device has no ICD bus error flag.
- **System initialisation:** `system/src/system.c` is a device file because the AK512 build also has to call
  `ADC3_Initialize()`. `test_hardware.py` checks that every numbered peripheral initialisation is called from
  `SYSTEM_Initialize`.

Verified on the board (2026-12-01):

- boot loader + harness programmed with the PKoB
- X2Cscope at 115200 baud, which also confirms the U1TX PPS code
- the control interrupt runs
- DC-link voltage 24.1 V at a 24 V supply
- phase-current offsets near mid-scale
- IBUS / IC_EXT at mid-scale
- boot loader: boot request, update, refusal of a corrupted image, recovery (`test_hw_boot_negative.py`)
- a generated project programmed through the boot loader, then the harness restored (`MC_tuner/test_hw_pwm_export.py`)

Not verified yet:

- LEDs and buttons
- a current-loop capture
- motor operation
- the CMP3 overcurrent window

## Tools

| tool | purpose |
|---|---|
| `tools/make_devicedb.py` | pins and peripherals of all dsPIC33A devices from the device family packs -> `devices_db/dspic33a.json` |
| `tools/make_adc512.py` | dsPIC33AK512MC510 ADC driver (channel table at the top) |
| `tools/gld512.py` | dsPIC33AK512MC510 linker scripts (application / boot loader) |
| `tools/ivt_gld.py` | interrupt vector table section of a boot loader linker script |
| `tools/cfgbits512.py` | configuration bits dsPIC33AK128MC106 -> dsPIC33AK512MC510 |
| `tools/atdf_regs.py` | register bitfields and value meanings from the DFP device files (`python atdf_regs.py AK512MC510 "PWM:CON"`) |
