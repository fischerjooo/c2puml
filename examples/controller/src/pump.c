#include "pump.h"

#define MAX_RPM 3000
static PumpState current;

static unsigned int clamp(unsigned int rpm) {
    return rpm > MAX_RPM ? MAX_RPM : rpm;
}

void Pump_SetSpeed(unsigned int rpm) {
    current.rpm = clamp(rpm);
    current.mode = current.rpm ? PUMP_RUNNING : PUMP_STOPPED;
}

PumpState Pump_Read(void) {
    return current;
}
