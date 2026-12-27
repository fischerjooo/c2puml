#ifndef PACKET_H
#define PACKET_H

typedef enum {
    PRESSURE = 1,
    TEMPERATURE = 2,
    SPEED = 3
} Channel;

typedef struct {
    Channel channel;
    int value;
} Sample;

typedef struct {
    unsigned int sequence;
#if WITH_TIME
    unsigned long time_ms;
#endif
    Sample sample;
} Packet;

#endif
