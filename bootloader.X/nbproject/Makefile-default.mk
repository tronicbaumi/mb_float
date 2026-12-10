#
# Generated Makefile - do not edit!
#
# Edit the Makefile in the project folder instead (../Makefile). Each target
# has a -pre and a -post target defined where you can add customized code.
#
# This makefile implements configuration specific macros and targets.


# Include project Makefile
ifeq "${IGNORE_LOCAL}" "TRUE"
# do not include local makefile. User is passing all local related variables already
else
include Makefile
# Include makefile containing local settings
ifeq "$(wildcard nbproject/Makefile-local-default.mk)" "nbproject/Makefile-local-default.mk"
include nbproject/Makefile-local-default.mk
endif
endif

# Environment
MKDIR=gnumkdir -p
RM=rm -f 
MV=mv 
CP=cp 

# Macros
CND_CONF=default
ifeq ($(TYPE_IMAGE), DEBUG_RUN)
IMAGE_TYPE=debug
OUTPUT_SUFFIX=elf
DEBUGGABLE_SUFFIX=elf
FINAL_IMAGE=${DISTDIR}/bootloader.X.${IMAGE_TYPE}.${OUTPUT_SUFFIX}
else
IMAGE_TYPE=production
OUTPUT_SUFFIX=hex
DEBUGGABLE_SUFFIX=elf
FINAL_IMAGE=${DISTDIR}/bootloader.X.${IMAGE_TYPE}.${OUTPUT_SUFFIX}
endif

ifeq ($(COMPARE_BUILD), true)
COMPARISON_BUILD=-mafrlcsj
else
COMPARISON_BUILD=
endif

# Object Directory
OBJECTDIR=build/${CND_CONF}/${IMAGE_TYPE}

# Distribution Directory
DISTDIR=dist/${CND_CONF}/${IMAGE_TYPE}

# Source Files Quoted if spaced
SOURCEFILES_QUOTED_IF_SPACED=mcc_generated_files/flash/src/flash.c mcc_generated_files/system/src/dmt.c mcc_generated_files/system/src/reset.c mcc_generated_files/system/src/clock.c mcc_generated_files/system/src/interrupt.c mcc_generated_files/system/src/system.c mcc_generated_files/system/src/config_bits.c mcc_generated_files/system/src/pins.c mcc_generated_files/system/src/dmt_asm.s mcc_generated_files/system/src/traps.c mcc_generated_files/system/src/where_was_i.s mcc_generated_files/uart/src/uart1.c mdfu/src/critical_region.S mdfu/src/flash_region0.c mdfu/src/flash_region1.c mdfu/src/single_partition/mdfu_boot_demo_single_partition.c mdfu/src/mdfu_command_processor.c mdfu/src/mdfu_internal_flash.c mdfu/src/mdfu_partition_boot.c mdfu/src/mdfu_partition_executable_crc.c mdfu/src/mdfu_partition_header.c mdfu/src/mdfu_recovery_authorization.c mdfu/src/mdfu_reset.c mdfu/src/mdfu_transport_uart.c mdfu/src/mdfu_verification_crc.c mdfu/src/ram_execution.c mdfu/src/irt.c main.c

# Object Files Quoted if spaced
OBJECTFILES_QUOTED_IF_SPACED=${OBJECTDIR}/mcc_generated_files/flash/src/flash.o ${OBJECTDIR}/mcc_generated_files/system/src/dmt.o ${OBJECTDIR}/mcc_generated_files/system/src/reset.o ${OBJECTDIR}/mcc_generated_files/system/src/clock.o ${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o ${OBJECTDIR}/mcc_generated_files/system/src/system.o ${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o ${OBJECTDIR}/mcc_generated_files/system/src/pins.o ${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o ${OBJECTDIR}/mcc_generated_files/system/src/traps.o ${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o ${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o ${OBJECTDIR}/mdfu/src/critical_region.o ${OBJECTDIR}/mdfu/src/flash_region0.o ${OBJECTDIR}/mdfu/src/flash_region1.o ${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o ${OBJECTDIR}/mdfu/src/mdfu_command_processor.o ${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o ${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o ${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o ${OBJECTDIR}/mdfu/src/mdfu_partition_header.o ${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o ${OBJECTDIR}/mdfu/src/mdfu_reset.o ${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o ${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o ${OBJECTDIR}/mdfu/src/ram_execution.o ${OBJECTDIR}/mdfu/src/irt.o ${OBJECTDIR}/main.o
POSSIBLE_DEPFILES=${OBJECTDIR}/mcc_generated_files/flash/src/flash.o.d ${OBJECTDIR}/mcc_generated_files/system/src/dmt.o.d ${OBJECTDIR}/mcc_generated_files/system/src/reset.o.d ${OBJECTDIR}/mcc_generated_files/system/src/clock.o.d ${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o.d ${OBJECTDIR}/mcc_generated_files/system/src/system.o.d ${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o.d ${OBJECTDIR}/mcc_generated_files/system/src/pins.o.d ${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o.d ${OBJECTDIR}/mcc_generated_files/system/src/traps.o.d ${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o.d ${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o.d ${OBJECTDIR}/mdfu/src/critical_region.o.d ${OBJECTDIR}/mdfu/src/flash_region0.o.d ${OBJECTDIR}/mdfu/src/flash_region1.o.d ${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o.d ${OBJECTDIR}/mdfu/src/mdfu_command_processor.o.d ${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o.d ${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o.d ${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o.d ${OBJECTDIR}/mdfu/src/mdfu_partition_header.o.d ${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o.d ${OBJECTDIR}/mdfu/src/mdfu_reset.o.d ${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o.d ${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o.d ${OBJECTDIR}/mdfu/src/ram_execution.o.d ${OBJECTDIR}/mdfu/src/irt.o.d ${OBJECTDIR}/main.o.d

# Object Files
OBJECTFILES=${OBJECTDIR}/mcc_generated_files/flash/src/flash.o ${OBJECTDIR}/mcc_generated_files/system/src/dmt.o ${OBJECTDIR}/mcc_generated_files/system/src/reset.o ${OBJECTDIR}/mcc_generated_files/system/src/clock.o ${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o ${OBJECTDIR}/mcc_generated_files/system/src/system.o ${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o ${OBJECTDIR}/mcc_generated_files/system/src/pins.o ${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o ${OBJECTDIR}/mcc_generated_files/system/src/traps.o ${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o ${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o ${OBJECTDIR}/mdfu/src/critical_region.o ${OBJECTDIR}/mdfu/src/flash_region0.o ${OBJECTDIR}/mdfu/src/flash_region1.o ${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o ${OBJECTDIR}/mdfu/src/mdfu_command_processor.o ${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o ${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o ${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o ${OBJECTDIR}/mdfu/src/mdfu_partition_header.o ${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o ${OBJECTDIR}/mdfu/src/mdfu_reset.o ${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o ${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o ${OBJECTDIR}/mdfu/src/ram_execution.o ${OBJECTDIR}/mdfu/src/irt.o ${OBJECTDIR}/main.o

# Source Files
SOURCEFILES=mcc_generated_files/flash/src/flash.c mcc_generated_files/system/src/dmt.c mcc_generated_files/system/src/reset.c mcc_generated_files/system/src/clock.c mcc_generated_files/system/src/interrupt.c mcc_generated_files/system/src/system.c mcc_generated_files/system/src/config_bits.c mcc_generated_files/system/src/pins.c mcc_generated_files/system/src/dmt_asm.s mcc_generated_files/system/src/traps.c mcc_generated_files/system/src/where_was_i.s mcc_generated_files/uart/src/uart1.c mdfu/src/critical_region.S mdfu/src/flash_region0.c mdfu/src/flash_region1.c mdfu/src/single_partition/mdfu_boot_demo_single_partition.c mdfu/src/mdfu_command_processor.c mdfu/src/mdfu_internal_flash.c mdfu/src/mdfu_partition_boot.c mdfu/src/mdfu_partition_executable_crc.c mdfu/src/mdfu_partition_header.c mdfu/src/mdfu_recovery_authorization.c mdfu/src/mdfu_reset.c mdfu/src/mdfu_transport_uart.c mdfu/src/mdfu_verification_crc.c mdfu/src/ram_execution.c mdfu/src/irt.c main.c



CFLAGS=
ASFLAGS=
LDLIBSOPTIONS=

############# Tool locations ##########################################
# If you copy a project from one host to another, the path where the  #
# compiler is installed may be different.                             #
# If you open this project with MPLAB X in the new host, this         #
# makefile will be regenerated and the paths will be corrected.       #
#######################################################################
# fixDeps replaces a bunch of sed/cat/printf statements that slow down the build
FIXDEPS=fixDeps

.build-conf:  ${BUILD_SUBPROJECTS}
ifneq ($(INFORMATION_MESSAGE), )
	@echo $(INFORMATION_MESSAGE)
endif
	${MAKE}  -f nbproject/Makefile-default.mk ${DISTDIR}/bootloader.X.${IMAGE_TYPE}.${OUTPUT_SUFFIX}

MP_PROCESSOR_OPTION=33AK128MC106
MP_LINKER_FILE_OPTION=,--script="p33AK128MC106.gld"
# ------------------------------------------------------------------------------------
# Rules for buildStep: compile
ifeq ($(TYPE_IMAGE), DEBUG_RUN)
${OBJECTDIR}/mcc_generated_files/flash/src/flash.o: mcc_generated_files/flash/src/flash.c  .generated_files/flags/default/24b2f84cb2b0a747e311f88ac155f4cbeab226c9 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/flash/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/flash/src/flash.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/flash/src/flash.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/flash/src/flash.c  -o ${OBJECTDIR}/mcc_generated_files/flash/src/flash.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/flash/src/flash.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/dmt.o: mcc_generated_files/system/src/dmt.c  .generated_files/flags/default/507069524c55b089517434e73a97415a29c174f0 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/dmt.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/dmt.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/dmt.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/dmt.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/dmt.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/reset.o: mcc_generated_files/system/src/reset.c  .generated_files/flags/default/fb2e8de878223703d4045040d2ac1981b8a95129 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/reset.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/reset.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/reset.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/reset.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/reset.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/clock.o: mcc_generated_files/system/src/clock.c  .generated_files/flags/default/a0da3d8b02aa31535bf48890ac214a560bcfc272 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/clock.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/clock.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/clock.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/clock.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/clock.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o: mcc_generated_files/system/src/interrupt.c  .generated_files/flags/default/1bece791da2ac977f6cac069d24e290894fdcd1b .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/interrupt.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/system.o: mcc_generated_files/system/src/system.c  .generated_files/flags/default/27bdb9951e682a69fd3b193a4e6363feab324a27 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/system.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/system.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/system.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/system.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/system.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o: mcc_generated_files/system/src/config_bits.c  .generated_files/flags/default/1215cbeeb9e4c9dc431670b4002213e9e5e4c9d6 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/config_bits.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/pins.o: mcc_generated_files/system/src/pins.c  .generated_files/flags/default/7b00b0cd68008530a0b46a228af9f823b8312878 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/pins.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/pins.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/pins.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/pins.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/pins.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/traps.o: mcc_generated_files/system/src/traps.c  .generated_files/flags/default/726824ed68f563fa5c0106def6ba6d0b9e3e2f06 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/traps.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/traps.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/traps.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/traps.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/traps.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o: mcc_generated_files/uart/src/uart1.c  .generated_files/flags/default/f2e33f7ecf48562dd7466e26aed1a371e6ae59d7 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/uart/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/uart/src/uart1.c  -o ${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/flash_region0.o: mdfu/src/flash_region0.c  .generated_files/flags/default/1c712a2f298cf10a2bbff705df95b03f6b987d96 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/flash_region0.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/flash_region0.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/flash_region0.c  -o ${OBJECTDIR}/mdfu/src/flash_region0.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/flash_region0.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/flash_region1.o: mdfu/src/flash_region1.c  .generated_files/flags/default/e2cc6491e134995574160f456163cc800d7a1f01 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/flash_region1.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/flash_region1.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/flash_region1.c  -o ${OBJECTDIR}/mdfu/src/flash_region1.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/flash_region1.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o: mdfu/src/single_partition/mdfu_boot_demo_single_partition.c  .generated_files/flags/default/7d29918704b7073263389be81638866fe20b66cd .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src/single_partition" 
	@${RM} ${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/single_partition/mdfu_boot_demo_single_partition.c  -o ${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_command_processor.o: mdfu/src/mdfu_command_processor.c  .generated_files/flags/default/d669c82d43ab96caad3fb2f1124919407cd22089 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_command_processor.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_command_processor.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_command_processor.c  -o ${OBJECTDIR}/mdfu/src/mdfu_command_processor.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_command_processor.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o: mdfu/src/mdfu_internal_flash.c  .generated_files/flags/default/d4fda152dc7cac21c6c1bb6d47a782ee7939785b .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_internal_flash.c  -o ${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o: mdfu/src/mdfu_partition_boot.c  .generated_files/flags/default/cc2bf45f47ebecdc1d8f013e9ceccf9965a4a487 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_partition_boot.c  -o ${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o: mdfu/src/mdfu_partition_executable_crc.c  .generated_files/flags/default/ce88f1617b33d02a01ba17ab52640d3e7a47e4ec .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_partition_executable_crc.c  -o ${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_partition_header.o: mdfu/src/mdfu_partition_header.c  .generated_files/flags/default/1992eecdd4992067f2abdb3ade76062dfe3ef61c .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_header.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_header.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_partition_header.c  -o ${OBJECTDIR}/mdfu/src/mdfu_partition_header.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_partition_header.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o: mdfu/src/mdfu_recovery_authorization.c  .generated_files/flags/default/69c5f2de1c8813a51dbd7af0a6f5fffa7f911836 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_recovery_authorization.c  -o ${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_reset.o: mdfu/src/mdfu_reset.c  .generated_files/flags/default/b8db0b8356396072f32a823f12a78ed7dfae435d .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_reset.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_reset.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_reset.c  -o ${OBJECTDIR}/mdfu/src/mdfu_reset.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_reset.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o: mdfu/src/mdfu_transport_uart.c  .generated_files/flags/default/5dc591829cd7320952b8c48f825e24752eff128f .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_transport_uart.c  -o ${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o: mdfu/src/mdfu_verification_crc.c  .generated_files/flags/default/38c409f8d4390edb0009abf097aa08832971e05a .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_verification_crc.c  -o ${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/ram_execution.o: mdfu/src/ram_execution.c  .generated_files/flags/default/1bb556e2d65164cf443d2a1d3ce2ab513d56a34b .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/ram_execution.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/ram_execution.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/ram_execution.c  -o ${OBJECTDIR}/mdfu/src/ram_execution.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/ram_execution.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/irt.o: mdfu/src/irt.c  .generated_files/flags/default/65474dd1098f408f58f2fa83353c5898aacff20d .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/irt.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/irt.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/irt.c  -o ${OBJECTDIR}/mdfu/src/irt.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/irt.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/main.o: main.c  .generated_files/flags/default/4c37e034da7ea0204e68d9b0d8652217364f2c5a .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}" 
	@${RM} ${OBJECTDIR}/main.o.d 
	@${RM} ${OBJECTDIR}/main.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  main.c  -o ${OBJECTDIR}/main.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/main.o.d"      -g -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1    -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
else
${OBJECTDIR}/mcc_generated_files/flash/src/flash.o: mcc_generated_files/flash/src/flash.c  .generated_files/flags/default/9c13dd9e886339bd3890dcfdc2af7113aed4e2d9 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/flash/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/flash/src/flash.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/flash/src/flash.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/flash/src/flash.c  -o ${OBJECTDIR}/mcc_generated_files/flash/src/flash.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/flash/src/flash.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/dmt.o: mcc_generated_files/system/src/dmt.c  .generated_files/flags/default/b887599630e67e6b9febc46e2ab60663bf55756 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/dmt.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/dmt.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/dmt.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/dmt.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/dmt.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/reset.o: mcc_generated_files/system/src/reset.c  .generated_files/flags/default/a23ed8daba8e22d118abdd0dbf8c1dc55f581044 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/reset.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/reset.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/reset.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/reset.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/reset.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/clock.o: mcc_generated_files/system/src/clock.c  .generated_files/flags/default/d699ec2f1659ad1d36716b27ee5f435c7afaf374 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/clock.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/clock.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/clock.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/clock.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/clock.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o: mcc_generated_files/system/src/interrupt.c  .generated_files/flags/default/ec6f071cf1b705fd13291c8abfcc5505af0227ff .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/interrupt.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/interrupt.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/system.o: mcc_generated_files/system/src/system.c  .generated_files/flags/default/bd042deb006b471f1bca5530451121da0eec41ca .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/system.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/system.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/system.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/system.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/system.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o: mcc_generated_files/system/src/config_bits.c  .generated_files/flags/default/12cb370d3cb8e860bcea198494fdc2964364d281 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/config_bits.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/config_bits.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/pins.o: mcc_generated_files/system/src/pins.c  .generated_files/flags/default/8384be8495df45092cd61b172d0b1c07f81580cc .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/pins.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/pins.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/pins.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/pins.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/pins.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/traps.o: mcc_generated_files/system/src/traps.c  .generated_files/flags/default/54a6eec5ffe73ee010ab1e64459321f85ba2811f .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/traps.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/traps.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/system/src/traps.c  -o ${OBJECTDIR}/mcc_generated_files/system/src/traps.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/system/src/traps.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o: mcc_generated_files/uart/src/uart1.c  .generated_files/flags/default/18b4c5528bc10f757c205f511b24f88c93bfc700 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/uart/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mcc_generated_files/uart/src/uart1.c  -o ${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mcc_generated_files/uart/src/uart1.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/flash_region0.o: mdfu/src/flash_region0.c  .generated_files/flags/default/15b551e7c2b412119cc528949e45610f133a2398 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/flash_region0.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/flash_region0.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/flash_region0.c  -o ${OBJECTDIR}/mdfu/src/flash_region0.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/flash_region0.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/flash_region1.o: mdfu/src/flash_region1.c  .generated_files/flags/default/e4f7f7f5b082e3dee9b7c7d5697cd88d734528ce .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/flash_region1.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/flash_region1.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/flash_region1.c  -o ${OBJECTDIR}/mdfu/src/flash_region1.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/flash_region1.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o: mdfu/src/single_partition/mdfu_boot_demo_single_partition.c  .generated_files/flags/default/d9d83f49fb9a1c489bb317ff3b02984ba106218a .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src/single_partition" 
	@${RM} ${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/single_partition/mdfu_boot_demo_single_partition.c  -o ${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/single_partition/mdfu_boot_demo_single_partition.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_command_processor.o: mdfu/src/mdfu_command_processor.c  .generated_files/flags/default/ebf18db2980abc97ecd906b4115e8097839ea46d .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_command_processor.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_command_processor.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_command_processor.c  -o ${OBJECTDIR}/mdfu/src/mdfu_command_processor.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_command_processor.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o: mdfu/src/mdfu_internal_flash.c  .generated_files/flags/default/d399bd13092ef4dfd4aa40bd02dfc1ecdaa46a0b .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_internal_flash.c  -o ${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_internal_flash.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o: mdfu/src/mdfu_partition_boot.c  .generated_files/flags/default/fd34ba8f19671955a275c10e1405f51b735c437f .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_partition_boot.c  -o ${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_partition_boot.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o: mdfu/src/mdfu_partition_executable_crc.c  .generated_files/flags/default/2dd11841a22a8a0419598de166be0271a95ccfab .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_partition_executable_crc.c  -o ${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_partition_executable_crc.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_partition_header.o: mdfu/src/mdfu_partition_header.c  .generated_files/flags/default/892e1ee454c4c326cbb1a64613e871c39f79935d .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_header.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_partition_header.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_partition_header.c  -o ${OBJECTDIR}/mdfu/src/mdfu_partition_header.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_partition_header.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o: mdfu/src/mdfu_recovery_authorization.c  .generated_files/flags/default/42f4415d02cc1e58409a3fe1403072c0b2d8d4ef .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_recovery_authorization.c  -o ${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_recovery_authorization.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_reset.o: mdfu/src/mdfu_reset.c  .generated_files/flags/default/d6bdafc66dd5c7190d1f68e5ee8ef5b6fac9191f .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_reset.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_reset.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_reset.c  -o ${OBJECTDIR}/mdfu/src/mdfu_reset.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_reset.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o: mdfu/src/mdfu_transport_uart.c  .generated_files/flags/default/47e440d9232e151328cc57c219c717d85f079491 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_transport_uart.c  -o ${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_transport_uart.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o: mdfu/src/mdfu_verification_crc.c  .generated_files/flags/default/d35ccad3f04c5d65455e9ff0a5bb880b94c91bb .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/mdfu_verification_crc.c  -o ${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/mdfu_verification_crc.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/ram_execution.o: mdfu/src/ram_execution.c  .generated_files/flags/default/47ffd18a24f929c1eaf59cb0b392dfad71d02d43 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/ram_execution.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/ram_execution.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/ram_execution.c  -o ${OBJECTDIR}/mdfu/src/ram_execution.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/ram_execution.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mdfu/src/irt.o: mdfu/src/irt.c  .generated_files/flags/default/2cd2d46f4d8464fb275088c9afe12f628203322d .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/irt.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/irt.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  mdfu/src/irt.c  -o ${OBJECTDIR}/mdfu/src/irt.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/irt.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/main.o: main.c  .generated_files/flags/default/4801d668b314e4349920eed8bb55a22b6b80bbea .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}" 
	@${RM} ${OBJECTDIR}/main.o.d 
	@${RM} ${OBJECTDIR}/main.o 
	${MP_CC} $(MP_EXTRA_CC_PRE)  main.c  -o ${OBJECTDIR}/main.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/main.o.d"        -g -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -O1 -I"mcc_generated_files/flash" -I"mcc_generated_files/uart" -I"mcc_generated_files/system" -I"mdfu" -msmart-io=1 -Wall -msfr-warn=off   -merrata=base_offset  -mdfp="${DFP_DIR}/xc16"
	
endif

# ------------------------------------------------------------------------------------
# Rules for buildStep: assemble
ifeq ($(TYPE_IMAGE), DEBUG_RUN)
${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o: mcc_generated_files/system/src/dmt_asm.s  .generated_files/flags/default/906f875140bdaf1f3f58b86e698b4b6ed1e16143 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o 
	${MP_CC} $(MP_EXTRA_AS_PRE)  mcc_generated_files/system/src/dmt_asm.s  -o ${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1  -omf=elf -DXPRJ_default=$(CND_CONF)    -Wa,-MD,"${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o.d",--defsym=__MPLAB_BUILD=1,--defsym=__ICD2RAM=1,--defsym=__MPLAB_DEBUG=1,--defsym=__DEBUG=1,--defsym=__MPLAB_DEBUGGER_PKOB4=1,-g,--no-relax$(MP_EXTRA_AS_POST)  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o: mcc_generated_files/system/src/where_was_i.s  .generated_files/flags/default/d066400bab1f05c0efe3c130c75d317cfbd04c12 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o 
	${MP_CC} $(MP_EXTRA_AS_PRE)  mcc_generated_files/system/src/where_was_i.s  -o ${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1  -omf=elf -DXPRJ_default=$(CND_CONF)    -Wa,-MD,"${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o.d",--defsym=__MPLAB_BUILD=1,--defsym=__ICD2RAM=1,--defsym=__MPLAB_DEBUG=1,--defsym=__DEBUG=1,--defsym=__MPLAB_DEBUGGER_PKOB4=1,-g,--no-relax$(MP_EXTRA_AS_POST)  -mdfp="${DFP_DIR}/xc16"
	
else
${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o: mcc_generated_files/system/src/dmt_asm.s  .generated_files/flags/default/9199ef49d644b6b6e152afde2729da1caf1afac4 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o 
	${MP_CC} $(MP_EXTRA_AS_PRE)  mcc_generated_files/system/src/dmt_asm.s  -o ${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -omf=elf -DXPRJ_default=$(CND_CONF)    -Wa,-MD,"${OBJECTDIR}/mcc_generated_files/system/src/dmt_asm.o.d",--defsym=__MPLAB_BUILD=1,-g,--no-relax$(MP_EXTRA_AS_POST)  -mdfp="${DFP_DIR}/xc16"
	
${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o: mcc_generated_files/system/src/where_was_i.s  .generated_files/flags/default/cc9d6d3905eb821c58d9bbdf4cde9f61d6654e29 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mcc_generated_files/system/src" 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o.d 
	@${RM} ${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o 
	${MP_CC} $(MP_EXTRA_AS_PRE)  mcc_generated_files/system/src/where_was_i.s  -o ${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -omf=elf -DXPRJ_default=$(CND_CONF)    -Wa,-MD,"${OBJECTDIR}/mcc_generated_files/system/src/where_was_i.o.d",--defsym=__MPLAB_BUILD=1,-g,--no-relax$(MP_EXTRA_AS_POST)  -mdfp="${DFP_DIR}/xc16"
	
endif

# ------------------------------------------------------------------------------------
# Rules for buildStep: assemblePreproc
ifeq ($(TYPE_IMAGE), DEBUG_RUN)
${OBJECTDIR}/mdfu/src/critical_region.o: mdfu/src/critical_region.S  .generated_files/flags/default/a40136244bd56a9dcb069502c2f9a084e9ded550 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/critical_region.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/critical_region.o 
	${MP_CC} $(MP_EXTRA_AS_PRE)  mdfu/src/critical_region.S  -o ${OBJECTDIR}/mdfu/src/critical_region.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/critical_region.o.d"  -D__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1  -omf=elf -DXPRJ_default=$(CND_CONF)    -Wa,-MD,"${OBJECTDIR}/mdfu/src/critical_region.o.asm.d",--defsym=__MPLAB_BUILD=1,--defsym=__ICD2RAM=1,--defsym=__MPLAB_DEBUG=1,--defsym=__DEBUG=1,--defsym=__MPLAB_DEBUGGER_PKOB4=1,-g,--no-relax$(MP_EXTRA_AS_POST)  -mdfp="${DFP_DIR}/xc16"
	
else
${OBJECTDIR}/mdfu/src/critical_region.o: mdfu/src/critical_region.S  .generated_files/flags/default/30ab1b7949ac7c995f64f2f5c6f03e45e3bd7854 .generated_files/flags/default/da39a3ee5e6b4b0d3255bfef95601890afd80709
	@${MKDIR} "${OBJECTDIR}/mdfu/src" 
	@${RM} ${OBJECTDIR}/mdfu/src/critical_region.o.d 
	@${RM} ${OBJECTDIR}/mdfu/src/critical_region.o 
	${MP_CC} $(MP_EXTRA_AS_PRE)  mdfu/src/critical_region.S  -o ${OBJECTDIR}/mdfu/src/critical_region.o  -c -mcpu=$(MP_PROCESSOR_OPTION)  -MP -MMD -MF "${OBJECTDIR}/mdfu/src/critical_region.o.d"  -omf=elf -DXPRJ_default=$(CND_CONF)    -Wa,-MD,"${OBJECTDIR}/mdfu/src/critical_region.o.asm.d",--defsym=__MPLAB_BUILD=1,-g,--no-relax$(MP_EXTRA_AS_POST)  -mdfp="${DFP_DIR}/xc16"
	
endif

# ------------------------------------------------------------------------------------
# Rules for buildStep: link
ifeq ($(TYPE_IMAGE), DEBUG_RUN)
${DISTDIR}/bootloader.X.${IMAGE_TYPE}.${OUTPUT_SUFFIX}: ${OBJECTFILES}  nbproject/Makefile-${CND_CONF}.mk    p33AK128MC106.gld
	@${MKDIR} ${DISTDIR} 
	${MP_CC} $(MP_EXTRA_LD_PRE)  -o ${DISTDIR}/bootloader.X.${IMAGE_TYPE}.${OUTPUT_SUFFIX}  ${OBJECTFILES_QUOTED_IF_SPACED}      -mcpu=$(MP_PROCESSOR_OPTION)        -D__DEBUG=__DEBUG -D__MPLAB_DEBUGGER_PKOB4=1  -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)      -Wl,,,--defsym=__MPLAB_BUILD=1,--defsym=__MPLAB_DEBUG=1,--defsym=__DEBUG=1,-D__DEBUG=__DEBUG,--defsym=__MPLAB_DEBUGGER_PKOB4=1,$(MP_LINKER_FILE_OPTION),--stack=16,--check-sections,--data-init,--pack-data,--handles,--no-gc-sections,--fill-upper=0,--stackguard=16,--ivt,--isr,--no-force-link,--smart-io,-Map="${DISTDIR}/${PROJECTNAME}.${IMAGE_TYPE}.map",--report-mem,--memorysummary,${DISTDIR}/memoryfile.xml$(MP_EXTRA_LD_POST)  -mdfp="${DFP_DIR}/xc16" 
	
else
${DISTDIR}/bootloader.X.${IMAGE_TYPE}.${OUTPUT_SUFFIX}: ${OBJECTFILES}  nbproject/Makefile-${CND_CONF}.mk   p33AK128MC106.gld
	@${MKDIR} ${DISTDIR} 
	${MP_CC} $(MP_EXTRA_LD_PRE)  -o ${DISTDIR}/bootloader.X.${IMAGE_TYPE}.${DEBUGGABLE_SUFFIX}  ${OBJECTFILES_QUOTED_IF_SPACED}      -mcpu=$(MP_PROCESSOR_OPTION)        -omf=elf -DXPRJ_default=$(CND_CONF)    $(COMPARISON_BUILD)  -Wl,,,--defsym=__MPLAB_BUILD=1,$(MP_LINKER_FILE_OPTION),--stack=16,--check-sections,--data-init,--pack-data,--handles,--no-gc-sections,--fill-upper=0,--stackguard=16,--ivt,--isr,--no-force-link,--smart-io,-Map="${DISTDIR}/${PROJECTNAME}.${IMAGE_TYPE}.map",--report-mem,--memorysummary,${DISTDIR}/memoryfile.xml$(MP_EXTRA_LD_POST)  -mdfp="${DFP_DIR}/xc16" 
	${MP_CC_DIR}\\xc-dsc-bin2hex ${DISTDIR}/bootloader.X.${IMAGE_TYPE}.${DEBUGGABLE_SUFFIX} -a  -omf=elf   -mdfp="${DFP_DIR}/xc16" 
	
endif


# Subprojects
.build-subprojects:


# Subprojects
.clean-subprojects:

# Clean Targets
.clean-conf: ${CLEAN_SUBPROJECTS}
	${RM} -r ${OBJECTDIR}
	${RM} -r ${DISTDIR}
