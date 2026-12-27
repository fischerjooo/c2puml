#ifndef CRYPTO_H
#define CRYPTO_H

#include "Std_Types.h"
#include "Rte_Csm_Type.h"

#define CRYPTO_OBJECT_HASH 30u
#define CRYPTO_PRIMITIVE_SHA256 31u

typedef struct {
    uint32 objectId;
    uint32 primitiveId;
} Crypto_ConfigType;

void Crypto_Init(const Crypto_ConfigType *configPtr);
Std_ReturnType Crypto_ProcessJob(uint32 objectId, Crypto_JobType *job);

#endif
