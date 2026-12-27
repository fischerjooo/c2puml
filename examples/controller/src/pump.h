#ifndef PUMP_H
#define PUMP_H

typedef enum {
    PUMP_STOPPED = 0,
    PUMP_RUNNING = 1
} PumpMode;

typedef struct {
    PumpMode mode;
    unsigned int rpm;
} PumpState;

void Pump_SetSpeed(unsigned int rpm);
PumpState Pump_Read(void);
#endif
