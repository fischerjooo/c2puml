#include "Crypto.h"
#include "SchM_Crypto.h"
#include "CryIf.h"

#include <openssl/evp.h>
#include <string.h>

/* One software driver object, one active request and no waiting queue. */
static const Crypto_ConfigType *driver;
static Crypto_JobType *pending;

void Crypto_Init(const Crypto_ConfigType *configPtr) {
    driver = configPtr;
}

static Std_ReturnType Hash(const Crypto_JobActionType *action) {
    const Crypto_DataInputType *input = action->jobInputsPtr;
    const Crypto_DataOutputType *output = action->jobOutputsPtr;
    uint8 digest[EVP_MAX_MD_SIZE];
    unsigned int length;

    if (EVP_Digest(input->dataPtr, input->dataLength, digest, &length,
                   EVP_sha256(), NULL) != 1) {
        return E_NOT_OK;
    }

    /* Csm_Hash permits a prefix when the requested buffer is smaller. */
    if (*output->dataLengthPtr < length) {
        length = *output->dataLengthPtr;
    }
    memcpy(output->dataPtr, digest, length);
    *output->dataLengthPtr = length;
    return E_OK;
}

Std_ReturnType Crypto_ProcessJob(uint32 objectId, Crypto_JobType *job) {
    if (driver == NULL || objectId != driver->objectId || job == NULL ||
        job->config == NULL || job->action == NULL) {
        return E_NOT_OK;
    }
    const Crypto_JobConfigType *config = job->config;
    const Crypto_JobActionType *action = job->action;
    if (config->jobService != CRYPTO_HASH || action->jobPrimitiveId != driver->primitiveId ||
        action->jobOperationMode != CRYPTO_OPERATIONMODE_SINGLECALL ||
        config->jobInputsCount != 1u || config->jobOutputsCount != 1u ||
        action->jobInputsPtr == NULL || action->jobOutputsPtr == NULL ||
        action->jobInputsPtr->dataPtr == NULL || action->jobInputsPtr->dataLength == 0u ||
        action->jobOutputsPtr->dataPtr == NULL || action->jobOutputsPtr->dataLengthPtr == NULL ||
        *action->jobOutputsPtr->dataLengthPtr == 0u) {
        return E_NOT_OK;
    }
    if (pending != NULL) {
        return CRYPTO_E_BUSY;
    }
    if (config->jobProcessingType == CRYPTO_PROCESSING_SYNC) {
        return Hash(action);
    }
    if (config->jobProcessingType != CRYPTO_PROCESSING_ASYNC) {
        return E_NOT_OK;
    }
    pending = job;
    return E_OK;
}

void Crypto_MainFunction(void) {
    if (pending != NULL) {
        Crypto_JobType *job = pending;
        Crypto_ResultType result = Hash(job->action);
        pending = NULL;
        CryIf_CallbackNotification(job, result);
    }
}
