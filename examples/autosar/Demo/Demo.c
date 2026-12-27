#include "Demo.h"
#include "Csm.h"
#include "CryIf.h"
#include "Crypto.h"
#include "SchM_Crypto.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Stand-ins for generated configuration. Initialize once before submitting jobs. */
static const Csm_ConfigType service = {
    .channelId = CRYIF_CHANNEL_HASH,
    .hashComplete = Demo_HashComplete
};
static const CryIf_ConfigType routing = {
    .channel = {CRYIF_CHANNEL_HASH, CRYPTO_OBJECT_HASH},
    .primitive = {CRYIF_PRIMITIVE_SHA256, CRYPTO_PRIMITIVE_SHA256}
};
static const Crypto_ConfigType driver = {
    .objectId = CRYPTO_OBJECT_HASH,
    .primitiveId = CRYPTO_PRIMITIVE_SHA256
};

static uint32 callbacks;
static uint32 completedId;
static Crypto_ResultType completedResult;

void Demo_HashComplete(uint32 jobId, Crypto_ResultType result) {
    ++callbacks;
    completedId = jobId;
    completedResult = result;
}

#define CHECK(condition) do { \
    if (!(condition)) { \
        fprintf(stderr, "Check failed at line %d: %s\n", __LINE__, #condition); \
        return EXIT_FAILURE; \
    } \
} while (0)

int main(void) {
    const uint8 message[] = {'a', 'b', 'c'};
    const uint8 expected[] = {
        0xba, 0x78, 0x16, 0xbf, 0x8f, 0x01, 0xcf, 0xea,
        0x41, 0x41, 0x40, 0xde, 0x5d, 0xae, 0x22, 0x23,
        0xb0, 0x03, 0x61, 0xa3, 0x96, 0x17, 0x7a, 0x9c,
        0xb4, 0x10, 0xff, 0x61, 0xf2, 0x00, 0x15, 0xad
    };
    const Crypto_OperationModeType mode = CRYPTO_OPERATIONMODE_SINGLECALL;
    uint8 sync[32], async[32] = {0};
    uint32 syncLength = sizeof(sync);
    uint32 asyncLength = sizeof(async);

    Crypto_Init(&driver);
    CryIf_Init(&routing);
    Csm_Init(&service);

    CHECK(Csm_Hash(CRYPTO_NO_ID, mode, message, sizeof(message), sync, &syncLength) == E_NOT_OK);
    CHECK(Csm_Hash(CSM_JOB_SYNC, mode, message, sizeof(message), sync, &syncLength) == E_OK);
    CHECK(syncLength == sizeof(expected) && memcmp(sync, expected, syncLength) == 0);

    /* The buffers stay alive until the scheduler tick completes the request. */
    CHECK(Csm_Hash(CSM_JOB_ASYNC, mode, message, sizeof(message), async, &asyncLength) == E_OK);
    CHECK(callbacks == 0u && async[0] == 0u);
    CHECK(Csm_Hash(CSM_JOB_ASYNC, mode, message, sizeof(message), sync, &syncLength) == CRYPTO_E_BUSY);
    CHECK(Csm_Hash(CSM_JOB_SYNC, mode, message, sizeof(message), sync, &syncLength) == CRYPTO_E_BUSY);

    Crypto_MainFunction();
    CHECK(callbacks == 1u && completedId == CSM_JOB_ASYNC && completedResult == E_OK);
    CHECK(asyncLength == syncLength && memcmp(sync, async, syncLength) == 0);
    Crypto_MainFunction();
    CHECK(callbacks == 1u);

    /* The object is free again. Request a shorter output and check the boundary. */
    uint8 prefix[9] = {0};
    uint32 length = 8u;
    CHECK(Csm_Hash(CSM_JOB_SYNC, mode, message, sizeof(message), prefix, &length) == E_OK);
    CHECK(length == 8u && memcmp(prefix, expected, length) == 0 && prefix[8] == 0u);

    puts("SHA-256 passed: sync, async, callback, busy, invalid job and truncation.");
    return EXIT_SUCCESS;
}
