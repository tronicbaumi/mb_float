/*******************************************************************************
* SOFTWARE LICENSE AGREEMENT
*
* (c) [2026] Microchip Technology Inc. and its subsidiaries
*
* Subject to your compliance with these terms, you may use this Microchip
* software and any derivatives exclusively with Microchip products.
* You are responsible for complying with third party license terms applicable to
* your use of third party software (including open source software) that may
* accompany this Microchip software.
*
* Redistribution of this Microchip software in source or binary form is allowed
* and must include the above terms of use and the following disclaimer with the
* distribution and accompanying materials.
*
* SOFTWARE IS "AS IS." NO WARRANTIES, WHETHER EXPRESS, IMPLIED OR STATUTORY,
* APPLY TO THIS SOFTWARE, INCLUDING ANY IMPLIED WARRANTIES OF NON-INFRINGEMENT,
* MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE. IN NO EVENT WILL
* MICROCHIP BE LIABLE FOR ANY INDIRECT, SPECIAL, PUNITIVE, INCIDENTAL OR
* CONSEQUENTIAL LOSS, DAMAGE, COST OR EXPENSE OF ANY KIND WHATSOEVER RELATED TO
* THE SOFTWARE, HOWEVER CAUSED, EVEN IF MICROCHIP HAS BEEN ADVISED OF THE
* POSSIBILITY OR THE DAMAGES ARE FORESEEABLE. TO THE FULLEST EXTENT ALLOWED BY
* LAW, MICROCHIP'S TOTAL LIABILITY ON ALL CLAIMS RELATED TO THE SOFTWARE WILL
* NOT EXCEED AMOUNT OF FEES, IF ANY, YOU PAID DIRECTLY TO MICROCHIP FOR THIS
* SOFTWARE
*
* You agree that you are solely responsible for testing the code and
* determining its suitability.  Microchip has no obligation to modify, test,
* certify, or support the code.
*
*******************************************************************************/
/* secure_gate.c -- see secure_gate.h
 *
 * Frame, both directions (MC_tuner/secure_link.py):
 *     request   C5 'M' 'G' '1'  command          length  payload[length]  sum
 *     response  C5 'M' 'G' '2'  command  status  length  payload[length]  sum
 * sum: all bytes after the four byte magic, modulo 256. */
#include <string.h>
#include <xc.h>

#include "secure_gate.h"
#include "monocypher.h"
#include "monocypher-ed25519.h"
#include "hal.h"
#include "mdfu_boot_entry.h"
#include "mdfu_config.h"

#include "secure_app_keys.h"

#define CMD_INFO            1u
#define CMD_BOOT            2u
#define CMD_CHALLENGE       3u
#define CMD_UNLOCK          4u

#define STATUS_OK           0u
#define STATUS_MOTOR_RUNS   1u
#define STATUS_REFUSED      2u
#define STATUS_UNKNOWN      3u

#define PROTOCOL_VERSION    1u
#define MAX_PAYLOAD         64u                 /* the signature */
#define NONCE_SIZE          32u
#define UNLOCK_TIMEOUT_MS   60000UL
#define UDID_ADDRESS        0x7F2BE0UL          /* 4 words, programming specification */


static struct
{
    uint8_t frame[2u + MAX_PAYLOAD + 1u];      /* command, length, payload, sum */
    uint8_t matched;                            /* bytes of the magic seen */
    uint8_t length;                             /* bytes of frame[] received */

    uint8_t tx[4u + 3u + MAX_PAYLOAD + 1u];
    uint8_t txLength; uint8_t txSent;

    uint8_t nonce[NONCE_SIZE];
    bool nonceValid;                            /* one unlock attempt per challenge */
    bool unlocked;
    volatile uint32_t idleMs;

    uint8_t forward;                            /* received byte for the X2Cscope library */
    bool forwardPending;
    bool bootPending;

    bool motorIdle;
    const volatile void *noise;
    size_t noiseLength;
    uint32_t counter;
} gate;

static void Respond(uint8_t command, uint8_t status, const uint8_t *payload, uint8_t length)
{
    uint8_t sum = 0u;

    gate.tx[0] = 0xC5u;
    gate.tx[1] = 'M';
    gate.tx[2] = 'G';
    gate.tx[3] = '2';
    gate.tx[4] = command;
    gate.tx[5] = status;
    gate.tx[6] = length;
    if (length != 0u)
    {
        (void)memcpy(&gate.tx[7], payload, length);
    }
    for (uint16_t i = 4u; i < (7u + length); i++)
    {
        sum += gate.tx[i];
    }
    gate.tx[7u + length] = sum;
    gate.txLength = 8u + length;
    gate.txSent = 0u;
}

static void Put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

/* no hardware random generator: hash of the unique device ID, the free running tick timer (the request arrives at an
 * unpredictable moment), the measured values (ADC noise), a counter and the previous challenge */
static void NewNonce(void)
{
    crypto_sha512_ctx hash;
    uint8_t digest[64];
    uint32_t timer = TMR1;

    gate.counter++;
    crypto_sha512_init(&hash);
    crypto_sha512_update(&hash, (const uint8_t *)UDID_ADDRESS, 16u);
    crypto_sha512_update(&hash, (const uint8_t *)&timer, sizeof(timer));
    crypto_sha512_update(&hash, (const uint8_t *)&gate.counter, sizeof(gate.counter));
    crypto_sha512_update(&hash, gate.nonce, sizeof(gate.nonce));
    if (gate.noise != NULL)
    {
        crypto_sha512_update(&hash, (const uint8_t *)gate.noise, gate.noiseLength);
    }
    timer = TMR1;
    crypto_sha512_update(&hash, (const uint8_t *)&timer, sizeof(timer));
    crypto_sha512_final(&hash, digest);
    (void)memcpy(gate.nonce, digest, NONCE_SIZE);
    gate.nonceValid = true;
}

static bool SignatureIsValid(const uint8_t *signature)
{
    static const char unlockContext[] = "MCF-UNLOCK1";
    static const uint8_t unlockPublicKey[32] = SECURE_UNLOCK_PUBLIC_KEY;
    uint8_t message[sizeof(unlockContext) - 1u + 4u + NONCE_SIZE];

    (void)memcpy(message, unlockContext, sizeof(unlockContext) - 1u);
    Put32(&message[sizeof(unlockContext) - 1u], SECURE_DEVICE_ID);
    (void)memcpy(&message[sizeof(unlockContext) - 1u + 4u], gate.nonce, NONCE_SIZE);
    return crypto_ed25519_check(signature, unlockPublicKey, message, sizeof(message)) == 0;
}

static void Info(void)
{
    uint8_t p[18];
    const uint32_t codeCrc = *(const volatile uint32_t *)(MDFU_CONFIG_EXECUTABLE_ORIGIN + 0x18UL);
    const uint32_t version = *(const volatile uint32_t *)(MDFU_CONFIG_MANIFEST_ADDRESS + 12UL);

    p[0] = PROTOCOL_VERSION;
    p[1] = gate.unlocked ? 0u : 1u;
    Put32(&p[2], codeCrc);
    Put32(&p[6], SECURE_DEVICE_ID);
    Put32(&p[10], version);
    Put32(&p[14], *(const volatile uint32_t *)UDID_ADDRESS);
    Respond(CMD_INFO, STATUS_OK, p, sizeof(p));
}

static void Execute(uint8_t command, const uint8_t *payload, uint8_t length)
{
    switch (command)
    {
        case CMD_INFO:
            Info();
            break;
        case CMD_BOOT:
            /* harmless while locked: the boot loader accepts signed images only */
            gate.bootPending = gate.motorIdle;
            Respond(command, gate.motorIdle ? STATUS_OK : STATUS_MOTOR_RUNS, NULL, 0u);
            break;
        case CMD_CHALLENGE:
            NewNonce();
            Respond(command, STATUS_OK, gate.nonce, NONCE_SIZE);
            break;
        case CMD_UNLOCK:
            if (!gate.motorIdle)                /* the check takes tens of milliseconds of the main loop */
            {
                Respond(command, STATUS_MOTOR_RUNS, NULL, 0u);
            }
            else if (gate.nonceValid && (length == 64u) && SignatureIsValid(payload))
            {
                gate.nonceValid = false;
                gate.idleMs = 0u;
                gate.unlocked = true;
                Respond(command, STATUS_OK, NULL, 0u);
            }
            else
            {
                gate.nonceValid = false;
                Respond(command, STATUS_REFUSED, NULL, 0u);
            }
            break;
        default:
            Respond(command, STATUS_UNKNOWN, NULL, 0u);
            break;
    }
}

/* every received byte, locked or not */
static void Parse(uint8_t byte)
{
    static const uint8_t requestMagic[4] = { 0xC5u, 'M', 'G', '1' };
    if (gate.matched < sizeof(requestMagic))
    {
        if (byte == requestMagic[gate.matched])
        {
            gate.matched++;
        }
        else
        {
            gate.matched = (byte == requestMagic[0]) ? 1u : 0u;
        }
        gate.length = 0u;
    }
    else
    {
        gate.frame[gate.length] = byte;
        gate.length++;
        if (!(gate.length < 2u))
        {
            if (gate.frame[1] > MAX_PAYLOAD)
            {
                gate.matched = 0u;
            }
            else if (gate.length == (3u + gate.frame[1]))
            {
                uint8_t sum = 0u;

                for (uint16_t i = 0u; i < (uint16_t)(gate.length - 1u); i++)
                {
                    sum += gate.frame[i];
                }
                if (sum == gate.frame[gate.length - 1u])
                {
                    Execute(gate.frame[0], &gate.frame[2], gate.frame[1]);
                }
                gate.matched = 0u;
            }
            else
            {
                /* no action */
            }
        }
    }
}

uint8_t SECURE_GateIsReceiveDataAvailable(void)
{
    if ((gate.txSent < gate.txLength) && HAL_UART_IsTxReady())
    {
        HAL_UART_Write(gate.tx[gate.txSent++]);
    }
    if (!gate.forwardPending && HAL_UART_IsRxReady())
    {
        const uint8_t byte = HAL_UART_Read();

        if (gate.unlocked)
        {
            gate.idleMs = 0u;
            gate.forward = byte;
            gate.forwardPending = true;
        }
        Parse(byte);
    }
    return (gate.forwardPending && gate.unlocked) ? 1u : 0u;
}

uint8_t SECURE_GateReceive(void)
{
    gate.forwardPending = false;
    return gate.forward;
}

void SECURE_GateService(bool motorIdle, const volatile void *noise, size_t noiseLength)
{
    gate.motorIdle = motorIdle;
    gate.noise = noise;
    gate.noiseLength = noiseLength;

    /* the X2Cscope library stops asking while it sends a reply of its own: keep our bytes moving */
    if ((gate.txSent < gate.txLength) && HAL_UART_IsTxReady())
    {
        HAL_UART_Write(gate.tx[gate.txSent++]);
    }
    /* reset into the boot loader once the answer is on the wire */
    if (gate.bootPending && (gate.txSent >= gate.txLength) && HAL_UART_IsTxReady())
    {
        gate.bootPending = false;
        if (motorIdle)
        {
            for (volatile uint32_t wait = 0u; wait < 200000UL; wait++) { }   /* shift register empty */
            MDFU_BootEntry();
        }
    }
}

void SECURE_GateTick(void)
{
    if (gate.unlocked)
    {
        gate.idleMs++;
        if (gate.idleMs >= UNLOCK_TIMEOUT_MS)
        {
            gate.unlocked = false;
            gate.forwardPending = false;
        }
    }
}
