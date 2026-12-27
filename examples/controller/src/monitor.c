#include "pump.h"

int Monitor_IsRunning(void) {
    return Pump_Read().mode == PUMP_RUNNING;
}
