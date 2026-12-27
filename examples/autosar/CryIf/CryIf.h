#ifndef CRYIF_H
#define CRYIF_H

#include "Std_Types.h"
#include "Rte_Csm_Type.h"

#define CRYIF_CHANNEL_HASH 20u
#define CRYIF_PRIMITIVE_SHA256 21u

typedef struct {
    uint32 channelId;
    uint32 objectId;
} CryIf_ChannelType;

typedef struct {
    uint32 primitiveId;
    uint32 driverPrimitiveId;
} CryIf_PrimitiveType;

typedef struct {
    CryIf_ChannelType channel;
    CryIf_PrimitiveType primitive;
} CryIf_ConfigType;

void CryIf_Init(const CryIf_ConfigType *configPtr);
Std_ReturnType CryIf_ProcessJob(uint32 channelId, Crypto_JobType *job);
void CryIf_CallbackNotification(Crypto_JobType *job, Crypto_ResultType result);

#endif
