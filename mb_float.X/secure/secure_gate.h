/* secure_gate.h -- the lock in front of X2Cscope of a secured application (build configuration "secure").
 *
 * X2Cscope can read and write the whole memory, so a secured board would hand out its firmware over the UART.  The gate sits
 * between the UART and the X2Cscope library: while locked, nothing reaches the library and only four commands are answered
 * (MC_tuner/secure_link.py).  Unlock = an Ed25519 signature of a fresh challenge with the unlock key of the key file. */
#ifndef SECURE_GATE_H
#define SECURE_GATE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* the UART callbacks of the X2Cscope library (motorBench/diagnostics.c) */
uint8_t SECURE_GateIsReceiveDataAvailable(void);
uint8_t SECURE_GateReceive(void);

/* main loop: motorIdle = no motor runs; noise = a RAM area with measured values, hashed into the challenge */
void SECURE_GateService(bool motorIdle, const volatile void *noise, size_t noiseLength);

/* 1 ms tick: the lock returns after 60 s without traffic */
void SECURE_GateTick(void);

#endif
