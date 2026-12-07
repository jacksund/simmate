# Lab Automation

The `lab_automation` app provides a set of tools for controlling laboratory
equipment, including sensors, actuators, and various control algorithms.

## Core Components

The app is organized into three main categories of components:

- **[Sensors](sensors.md)**: Interfaces for reading data from hardware (e.g., temperature probes, cameras).
- **[Actuators](#)**: Interfaces for sending commands to hardware (e.g., pumps, stirrers, heaters).
- **[Controllers](controllers.md)**: Algorithms that process sensor data to determine the appropriate actuator output.
- **[Devices](devices.md)**: High-level objects that combine sensors, actuators, and controllers into a unified interface (e.g., a stirring hot plate).

## Running Devices

Devices can be run from a Raspberry Pi (or similar computer) and tracked by a
Simmate server with the `simmate-lab` command. For example,
`simmate-lab hotplate start` runs a stirring hot plate and reports its readings
to the Lab Automation dashboard (or runs it offline with `--offline`). See
[Devices](devices.md) for setup.

