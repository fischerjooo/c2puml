#include <stddef.h>

#include "CryIf.h"
#include "Crypto.h"
#include "Csm.h"

static const CryIf_ConfigType *routing;

void CryIf_Init(const CryIf_ConfigType *configPtr) {
    routing = configPtr;
}

Std_ReturnType CryIf_ProcessJob(uint32 channelId, Crypto_JobType *job) {
    if (routing == NULL || channelId != routing->channel.channelId ||
        job == NULL || job->config == NULL || job->action == NULL ||
        job->config->jobPrimitiveId != routing->primitive.primitiveId ||
        job->config->jobKeyId != CRYPTO_NO_ID) {
        return E_NOT_OK;
    }

    /* Translate the primitive independently of the channel-to-object route. */
    job->action->jobPrimitiveId = routing->primitive.driverPrimitiveId;
    job->action->jobKeyId = CRYPTO_NO_ID;
    return Crypto_ProcessJob(routing->channel.objectId, job);
}

void CryIf_CallbackNotification(Crypto_JobType *job, Crypto_ResultType result) {
    if (routing != NULL && job != NULL) {
        Csm_CallbackNotification(job, result);
    }
}
