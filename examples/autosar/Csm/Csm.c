#include <stddef.h>

#include "Csm.h"
#include "CryIf.h"

/* The two jobs share a channel and primitive but complete differently. */
static const Crypto_JobConfigType syncHash = {
    .jobId = CSM_JOB_SYNC,
    .jobPrimitiveId = CRYIF_PRIMITIVE_SHA256,
    .jobKeyId = CRYPTO_NO_ID,
    .jobCallbackId = CRYPTO_NO_ID,
    .jobProcessingType = CRYPTO_PROCESSING_SYNC,
    .jobService = CRYPTO_HASH,
    .jobInputsCount = 1u, .jobOutputsCount = 1u
};

static const Crypto_JobConfigType asyncHash = {
    .jobId = CSM_JOB_ASYNC,
    .jobPrimitiveId = CRYIF_PRIMITIVE_SHA256,
    .jobKeyId = CRYPTO_NO_ID,
    .jobCallbackId = CSM_CALLBACK_HASH,
    .jobProcessingType = CRYPTO_PROCESSING_ASYNC,
    .jobService = CRYPTO_HASH,
    .jobInputsCount = 1u, .jobOutputsCount = 1u
};

/* One persistent set of descriptors per job, with caller-owned buffers. */
typedef struct {
    Crypto_JobType job;
    Crypto_JobActionType action;
    Crypto_DataInputType inputs[1];
    Crypto_DataOutputType outputs[1];
} Csm_HashSlotType;

static Csm_HashSlotType syncSlot;
static Csm_HashSlotType asyncSlot;
static Crypto_JobType *inFlight;
static const Csm_ConfigType *service;

void Csm_Init(const Csm_ConfigType *configPtr) {
    service = configPtr;
}

Std_ReturnType Csm_Hash(uint32 jobId, Crypto_OperationModeType mode,
                        const uint8 *dataPtr, uint32 dataLength,
                        uint8 *resultPtr, uint32 *resultLengthPtr) {
    if (service == NULL || mode != CRYPTO_OPERATIONMODE_SINGLECALL ||
        dataPtr == NULL || dataLength == 0u || resultPtr == NULL ||
        resultLengthPtr == NULL || *resultLengthPtr == 0u) {
        return E_NOT_OK;
    }

    Csm_HashSlotType *slot;
    if (jobId == syncHash.jobId) {
        slot = &syncSlot;
        slot->job.config = &syncHash;
    } else if (jobId == asyncHash.jobId && service->hashComplete != NULL) {
        /* Reject a second submission before overwriting live buffer pointers. */
        if (inFlight != NULL) {
            return CRYPTO_E_BUSY;
        }
        slot = &asyncSlot;
        slot->job.config = &asyncHash;
    } else {
        return E_NOT_OK;
    }

    slot->inputs[0] = (Crypto_DataInputType){dataPtr, dataLength, CRYPTO_NO_ID};
    slot->outputs[0] = (Crypto_DataOutputType){resultPtr, resultLengthPtr, CRYPTO_NO_ID};
    slot->action = (Crypto_JobActionType){
        .jobInputsPtr = slot->inputs,
        .jobOutputsPtr = slot->outputs,
        .jobTargetKeyId = CRYPTO_NO_ID,
        .jobOperationMode = mode
    };
    slot->job.action = &slot->action;
    Std_ReturnType status = CryIf_ProcessJob(service->channelId, &slot->job);
    if (status == E_OK && slot->job.config->jobProcessingType == CRYPTO_PROCESSING_ASYNC) {
        inFlight = &slot->job;
    }
    return status;
}

void Csm_CallbackNotification(Crypto_JobType *job, Crypto_ResultType result) {
    if (job != NULL && job == inFlight && job->config->jobCallbackId == CSM_CALLBACK_HASH) {
        inFlight = NULL;
        service->hashComplete(job->config->jobId, result);
    }
}
