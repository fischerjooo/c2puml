// Files are copied into a new workspace for every example.
const controller = CONTROLLER_FILES;
const select = (...names) =>
  Object.fromEntries(names.map((name) => [name, controller[name]]));
const pump = select(
  "src/pump.h",
  "src/pump.c",
  "src/monitor.c",
  "architecture.puml.j2",
  "c2puml.yaml",
);
const packet = select("telemetry/packet.h", "telemetry.yaml");
export const starterTemplate = `@startuml {{ diagram_name }}
hide circle
skinparam shadowing false
skinparam roundcorner 12
skinparam classAttributeIconSize 0
skinparam defaultFontName SansSerif
skinparam defaultFontColor #25314A
skinparam classBorderColor #7586B0
skinparam arrowColor #667393
skinparam classFontStyle bold
skinparam ranksep 44

{% for node in nodes %}
{{ node.puml }}
{% endfor %}

{% for edge in edges %}
{{ edge.puml }}
{% endfor %}
@enduml
`;
const motorHeader = `#ifndef MOTOR_H
#define MOTOR_H

#include <stdint.h>

// Operating modes
typedef enum {
    STOPPED,
    RUNNING,
    FAULT
} MotorMode;

// Drive configuration
typedef struct {
    uint16_t max_rpm;
    uint8_t  pole_pairs;
} MotorConfig;

// Runtime state
typedef struct {
    MotorConfig config;
    MotorMode   mode;
    uint16_t    rpm;
} Motor;

void Motor_Init(Motor *motor);
void Motor_Start(Motor *motor);
void Motor_Stop(Motor *motor);

#endif /* MOTOR_H */
`;
const motorImpl = `#include "motor.h"

void Motor_Init(Motor *motor) {
    motor->mode = STOPPED;
    motor->rpm = 0;
}

void Motor_Start(Motor *motor) {
    motor->mode = RUNNING;
    motor->rpm = motor->config.max_rpm;
}

void Motor_Stop(Motor *motor) {
    motor->mode = STOPPED;
    motor->rpm = 0;
}
`;
export const starterConfig = `source_folders: ["."]
render:
  roots: ["*.c", "*.h"]
  member_order: source
  group_by_visibility: false
`;
const motor = {
  "include/motor.h": motorHeader,
  "src/motor.c": motorImpl,
  "src/main.c": `#include "motor.h"

int main(void) {
    Motor motor = { .config = { 3000, 4 } };
    Motor_Init(&motor);
    Motor_Start(&motor);
    Motor_Stop(&motor);
    return 0;
}
`,
  "c2puml.yaml": `project_name: Motor controller
source_folders: [include, src]
render:
  roots: [motor.h]
  template: templates/motor.puml.j2
  sections: [functions]
  labels: {functions: ""}
  member_order: source
  colors:
    header: "#E8E8FF"
    source: "#E1EDFF"
    struct: "#DDF5EF"
    enum: "#FFF0D7"
  format:
    field: "{{ item.name }} : {{ type_name }}"
    relationship: "{{ edge.source }} --> {{ edge.target }} : {{ edge.kind }}"
`,
  "templates/motor.puml.j2": starterTemplate.replace(
    "{{ edge.puml }}",
    `{% if edge.kind != "declares" or edge.target not in (edges | selectattr("kind", "equalto", "uses") | map(attribute="target") | list) %}
{{ edge.puml }}
{% endif %}`,
  ),
};
function demo(name, description, files, active, config = "", profile = "") {
  return { name, description, files, active, config, profile };
}
// The index of each example is stored in users’ saved workspaces. Append new entries.
export const examples = [
  demo(
    "Motor controller",
    "Explore an embedded API, its records and operating modes.",
    motor,
    "include/motor.h",
    "c2puml.yaml",
  ),
  demo(
    "Hello C",
    "Start with a single declaration.",
    {
      "hello.h":
        "// Add a declaration to update the diagram.\nvoid hello(const char *name);\n",
    },
    "hello.h",
  ),
  demo(
    "Firmware architecture",
    "Follow include relationships across the pump project.",
    pump,
    "src/monitor.c",
    "c2puml.yaml",
    "architecture",
  ),
  demo(
    "Pump API",
    "Rename operations and customize function signatures.",
    pump,
    "src/pump.h",
    "c2puml.yaml",
    "api",
  ),
  demo(
    "Telemetry packet",
    "Switch to the timestamped profile to include time_ms.",
    packet,
    "telemetry/packet.h",
    "telemetry.yaml",
  ),
  demo(
    "Time-stamped data",
    "Inspect the other build variant and edit its defines.",
    packet,
    "telemetry/packet.h",
    "telemetry.yaml",
    "timestamped",
  ),
  demo(
    "Template workshop",
    "Change a Jinja layout for a whole project.",
    pump,
    "architecture.puml.j2",
    "c2puml.yaml",
    "architecture",
  ),
  demo(
    "Driver interfaces",
    "Explore function pointers, a union and nested types.",
    {
      "driver.h": `typedef union {
    int code;
    const char *message;
} Status;

typedef void (*Callback)(Status result);

typedef struct {
    Callback done;
    struct {
        unsigned int port;
        unsigned int pin;
    } gpio;
} Driver;

Status start(Driver *driver);
`,
    },
    "driver.h",
  ),
  demo(
    "Layered firmware",
    "Trace dependencies from the application through a service to a driver.",
    {
      "app/main.c":
        '#include "service.h"\nint main(void) { return Service_Run(); }\n',
      "service/service.h": '#include "sensor.h"\nint Service_Run(void);\n',
      "service/service.c":
        '#include "service.h"\nint Service_Run(void) { return Sensor_Read(); }\n',
      "io/sensor.h": "int Sensor_Read(void);\n",
      "c2puml.yaml":
        "include_depth: 2\nsource_folders: [app, service, io]\nrender:\n  scope: project\n  sections: [functions]\n",
    },
    "app/main.c",
    "c2puml.yaml",
  ),
  demo(
    "Many files",
    "Select a module from 120 generated headers.",
    Object.fromEntries(
      Array.from({ length: 120 }, (_, i) => [
        "include/module_" + i + ".h",
        `typedef struct { int value; } Module${i};\nvoid Module${i}_Init(void);\n`,
      ]),
    ),
    "include/module_0.h",
  ),
  {
    slug: "autosar",
    name: "AUTOSAR Crypto Stack",
    description:
      "Explore Csm, CryIf and the Crypto Driver. Switch profiles to inspect job types and interfaces.",
    files: AUTOSAR_FILES,
    active: "Csm/Csm.c",
    config: "c2puml.yaml",
    profile: "architecture",
  },
];
