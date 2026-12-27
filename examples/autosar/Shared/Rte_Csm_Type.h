#ifndef RTE_CSM_TYPE_H
#define RTE_CSM_TYPE_H

#include "Std_Types.h"

/* R26-11 subset for one unkeyed hash service. No I/O redirection or verification. */
typedef uint8 Crypto_ProcessingType;
typedef uint8 Crypto_ServiceInfoType;
typedef uint8 Crypto_OperationModeType;
typedef uint8 Crypto_ResultType;

#define CRYPTO_PROCESSING_ASYNC 0u
#define CRYPTO_PROCESSING_SYNC 1u
#define CRYPTO_HASH 0u
#define CRYPTO_OPERATIONMODE_SINGLECALL 0x07u
#define CRYPTO_E_BUSY 2u
#define CRYPTO_NO_ID UINT32_MAX

typedef struct {
    const uint8 *dataPtr;
    uint32 dataLength;
    uint32 keyId;
} Crypto_DataInputType;

typedef struct {
    uint8 *dataPtr;
    uint32 *dataLengthPtr;
    uint32 keyId;
} Crypto_DataOutputType;

/* Invariant job description. IDs belong to the upper side of CryIf. */
typedef struct {
    uint32 jobId;
    uint32 jobPriority;
    uint32 jobPrimitiveId;
    uint32 jobKeyId;
    uint32 jobCallbackId;
    Crypto_ProcessingType jobProcessingType;
    Crypto_ServiceInfoType jobService;
    uint8 jobInputsCount;
    uint8 jobOutputsCount;
} Crypto_JobConfigType;

/* Per-request state. CryIf supplies the driver-side primitive ID here. */
typedef struct {
    Crypto_DataInputType *jobInputsPtr;
    Crypto_DataOutputType *jobOutputsPtr;
    uint32 jobPrimitiveId;
    uint32 jobKeyId;
    uint32 jobTargetKeyId;
    Crypto_OperationModeType jobOperationMode;
} Crypto_JobActionType;

typedef struct {
    const Crypto_JobConfigType *config;
    Crypto_JobActionType *action;
} Crypto_JobType;

#endif
