#ifndef CSM_H
#define CSM_H

#include "Std_Types.h"
#include "Rte_Csm_Type.h"

#define CSM_JOB_SYNC 10u
#define CSM_JOB_ASYNC 11u
#define CSM_CALLBACK_HASH 12u

typedef void (*Csm_CallbackType)(uint32 jobId, Crypto_ResultType result);

typedef struct {
    uint32 channelId;
    Csm_CallbackType hashComplete;
} Csm_ConfigType;

void Csm_Init(const Csm_ConfigType *configPtr);

/* For asynchronous calls, keep the input, output and length valid until completion. */
Std_ReturnType Csm_Hash(uint32 jobId, Crypto_OperationModeType mode,
                        const uint8 *dataPtr, uint32 dataLength,
                        uint8 *resultPtr, uint32 *resultLengthPtr);

void Csm_CallbackNotification(Crypto_JobType *job, Crypto_ResultType result);

#endif
