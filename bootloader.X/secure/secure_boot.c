/* secure_boot.c -- signed and encrypted firmware update, see secure_boot.h
 *
 * Order of an update: manifest signature -> erase -> decrypt and program -> ciphertext hash -> manifest written LAST ->
 * signature and hash of what is in the flash -> version counter.  Power lost anywhere leaves a board whose application
 * does not verify: it waits in the boot loader for the next image. */
#include <string.h>
#include <xc.h>

#include "secure_boot.h"
#include "monocypher.h"
#include "monocypher-ed25519.h"

#include "mdfu_config.h"
#include "mdfu_internal_flash.h"
#include "mdfu_partition.h"
#include "mdfu_partition_executable.h"
#include "critical_region.h"

#include "secure_boot_keys.h"
#include "secure_boot_options.h"

#define MANIFEST_SIZE       256u
#define SIGNED_SIZE         192u
#define FORMAT_VERSION      1u
#define CHACHA_BLOCK        64u

/* offsets in the manifest (MC_tuner/secure_image.py) */
#define OFF_FORMAT          4u
#define OFF_HEADER_SIZE     6u
#define OFF_DEVICE          8u
#define OFF_VERSION         12u
#define OFF_LENGTH          16u
#define OFF_NONCE           20u
#define OFF_SHA_PLAIN       32u
#define OFF_SHA_CIPHER      96u
#define OFF_SIGNATURE       192u


static struct
{
    uint8_t manifest[MANIFEST_SIZE];
    uint32_t received;                  /* bytes of the .sbin so far */
    uint32_t blockCounter;
    crypto_sha512_ctx cipherHash;
    bool authentic;                     /* manifest checked, application erased */
    bool failed;
} update;

static uint32_t Read32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* ---------------------------------------------------------------------------------------------- security version */
/* The page holds 16 byte records {version, ~version, 0xFFFFFFFF, 0xFFFFFFFF}; the highest valid one counts.  It is a
 * flash protection region of its own (region 2): read only, except while the boot loader appends here. */
#define VERSION_RECORDS     (MDFU_CONFIG_VERSION_PAGE_LENGTH / 16u)

static uint32_t StoredVersion(void)
{
    const volatile uint32_t *page = (const volatile uint32_t *)MDFU_CONFIG_VERSION_PAGE_ADDRESS;
    uint32_t highest = 0u;

    for (uint32_t i = 0u; i < VERSION_RECORDS; i++)
    {
        uint32_t value = page[4u * i];
        if ((page[(4u * i) + 1u] == ~value) && (value > highest))
        {
            highest = value;
        }
    }
    return highest;
}

static bool VersionPageWritable(bool writable)
{
    bool done;

    CRITICAL_REGION_Begin();
    PR2LOCK = 0xB7370003UL;                             /* key + unlocked */
    PR2CTRLbits.WR = writable ? 1u : 0u;
    PR2LOCK = 0xB7370000UL;                             /* key + locked */
    done = (PR2CTRLbits.WR == (writable ? 1u : 0u));
    CRITICAL_REGION_End();
    return done;
}

static bool AppendVersion(uint32_t version)
{
    bool result;

    const volatile uint32_t *page = (const volatile uint32_t *)MDFU_CONFIG_VERSION_PAGE_ADDRESS;
    uint32_t record[4] = { version, ~version, 0xFFFFFFFFUL, 0xFFFFFFFFUL };
    uint32_t slot;
    bool ok = true;

    for (slot = 0u; slot < VERSION_RECORDS; slot++)
    {
        if ((page[4u * slot] == 0xFFFFFFFFUL) && (page[(4u * slot) + 1u] == 0xFFFFFFFFUL))
        {
            break;
        }
    }
    if (!VersionPageWritable(true))
    {
        result = false;
    }
    else
    {
        if (slot == VERSION_RECORDS)                        /* full after 256 raises: start over */
        {
            ok = MDFU_INTERNAL_FLASH_BlockErase(MDFU_CONFIG_VERSION_PAGE_ADDRESS, MDFU_CONFIG_VERSION_PAGE_LENGTH);
            slot = 0u;
        }
        if (ok)
        {
            ok = MDFU_INTERNAL_FLASH_Write(MDFU_CONFIG_VERSION_PAGE_ADDRESS + (16u * slot), sizeof(record), (const uint8_t *)record);
        }
        if (!VersionPageWritable(false))
        {
            ok = false;
        }
        result = ok && (StoredVersion() >= version);
    }

    return result;
}

/* ------------------------------------------------------------------------------------------------------ manifest */
static bool ManifestIsAuthentic(const uint8_t *manifest)
{
    bool result;

    static const uint8_t signPublicKey[32] = SECURE_SIGN_PUBLIC_KEY;
    static const uint8_t manifestMagic[4] = { 0x4Du, 0x43u, 0x53u, 0x42u };   /* "MCSB" */
    if ((memcmp(manifest, manifestMagic, sizeof(manifestMagic)) != 0)
        || (Read32(&manifest[OFF_FORMAT]) != (FORMAT_VERSION | ((uint32_t)MANIFEST_SIZE << 16)))
        || (Read32(&manifest[OFF_DEVICE]) != SECURE_DEVICE_ID)
        || (Read32(&manifest[OFF_LENGTH]) != MDFU_CONFIG_EXECUTABLE_LENGTH)
        || (Read32(&manifest[OFF_VERSION]) < StoredVersion())
        || (Read32(&manifest[OFF_VERSION]) == 0xFFFFFFFFUL))
    {
        result = false;
    }
    else
    {
        result = crypto_ed25519_check(&manifest[OFF_SIGNATURE], signPublicKey, manifest, SIGNED_SIZE) == 0;
    }

    return result;
}

/* -------------------------------------------------------------------------------------------------------- update */
void SECURE_UpdateBegin(void)
{
    crypto_wipe(&update, sizeof(update));
}

static bool EraseApplication(void)
{
    bool result;

    if (executable.modeChange(MDFU_PARTITION_MODE_READ & MDFU_PARTITION_MODE_WRITE) != MDFU_PARTITION_STATUS_SUCCESS)
    {
        result = false;
    }
    else
    {
        result = executable.erase() == MDFU_PARTITION_STATUS_SUCCESS;
    }

    return result;
}

static bool ProgramPiece(const uint8_t *data, size_t length)
{
    bool result;

    static const uint8_t encryptionKey[32] = SECURE_ENCRYPTION_KEY;
    static uint8_t plain[MDFU_CONFIG_MAX_COMMAND_DATA_LENGTH];
    uint32_t offset = update.received - MANIFEST_SIZE;
    bool last = (offset + length) == MDFU_CONFIG_EXECUTABLE_LENGTH;
    bool ok;

    /* the key stream continues block-wise: every piece but the last is a multiple of 64 bytes */
    if ((length > sizeof(plain)) || ((offset + length) > MDFU_CONFIG_EXECUTABLE_LENGTH)
        || (!last && ((length % CHACHA_BLOCK) != 0u)))
    {
        result = false;
    }
    else
    {
        crypto_sha512_update(&update.cipherHash, data, length);
        update.blockCounter = crypto_chacha20_ietf(plain, data, length, encryptionKey, &update.manifest[OFF_NONCE],
                                                   update.blockCounter);
        ok = executable.write(offset, length, plain) == MDFU_PARTITION_STATUS_SUCCESS;
        crypto_wipe(plain, sizeof(plain));
        result = ok;
    }

    return result;
}

bool SECURE_UpdateWrite(const uint8_t *data, size_t length)
{
    size_t used = 0u;

    while ((used < length) && !update.failed)
    {
        if (update.received < MANIFEST_SIZE)
        {
            size_t take = MANIFEST_SIZE - update.received;
            if (take > (length - used))
            {
                take = length - used;
            }
            (void)memcpy(&update.manifest[update.received], &data[used], take);
            update.received += take;
            used += take;
            if (update.received == MANIFEST_SIZE)
            {
                crypto_sha512_init(&update.cipherHash);
                update.authentic = ManifestIsAuthentic(update.manifest) && EraseApplication();
                update.failed = !update.authentic;
            }
        }
        else
        {
            update.failed = !update.authentic || !ProgramPiece(&data[used], length - used);
            update.received += length - used;
            used = length;
        }
    }
    return !update.failed;
}

bool SECURE_UpdateFinish(void)
{
    bool result;

    uint8_t hash[64];

    if (update.failed || !update.authentic || (update.received != (MANIFEST_SIZE + MDFU_CONFIG_EXECUTABLE_LENGTH)))
    {
        result = false;
    }
    else
    {
        update.authentic = false;                           /* once: the hash context is consumed */
        crypto_sha512_final(&update.cipherHash, hash);
        if (memcmp(hash, &update.manifest[OFF_SHA_CIPHER], sizeof(hash)) != 0)
        {
            result = false;
        }
        else
        {
            result = MDFU_INTERNAL_FLASH_Write(MDFU_CONFIG_MANIFEST_ADDRESS, MANIFEST_SIZE, update.manifest);
        }
    }

    return result;
}

bool SECURE_UpdateCommitVersion(void)
{
    uint32_t version = Read32(&update.manifest[OFF_VERSION]);

    return (version <= StoredVersion()) || AppendVersion(version);
}

/* --------------------------------------------------------------------------------------------------------- start */
bool SECURE_VerifyInstalled(void)
{
    bool result;

    const uint8_t *manifest = (const uint8_t *)MDFU_CONFIG_MANIFEST_ADDRESS;
    uint8_t hash[64];

    if (!ManifestIsAuthentic(manifest))
    {
        result = false;
    }
    else
    {
        crypto_sha512(hash, (const uint8_t *)MDFU_CONFIG_EXECUTABLE_ORIGIN, MDFU_CONFIG_EXECUTABLE_LENGTH);
        result = memcmp(hash, &manifest[OFF_SHA_PLAIN], sizeof(hash)) == 0;
    }

    return result;
}

/* the stack grows upwards: a large frame here covers what the deeper calls of the checks and the update used */
static void __attribute__((noinline)) ScrubStack(void)
{
    uint8_t scratch[6144];

    crypto_wipe(scratch, sizeof(scratch));
}

bool SECURE_PrepareLaunch(void)
{
    bool locked;

    CRITICAL_REGION_Begin();
    PR2LOCK = 0xB7370003UL;
    PR2CTRLbits.WR = 0u;
    PR2LOCK = 0xB7370001UL;                             /* locked until reset */
    locked = (PR2CTRLbits.WR == 0u) && ((PR2LOCK & 3UL) == 1UL);
    CRITICAL_REGION_End();
    crypto_wipe(&update, sizeof(update));
    ScrubStack();
    return locked;
}
