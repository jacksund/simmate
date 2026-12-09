# Devices

Devices are high-level objects that combine sensors, actuators, and controllers
into a unified interface. They are designed to simplify the control of complex
laboratory equipment.

## Raspberry Pi Setup

Before running devices on a Raspberry Pi, install simmate with
`uv sync --all-extras` and then run:

```bash
simmate-lab setup
```

This checks each of the steps below and fixes any that are missing. Some steps
use sudo, so you may be asked for your password. It is safe to run again, so
you can also use it to check a Pi.

1. **Installs `lgpio`** with apt. `gpiozero` needs `lgpio` to control the GPIO
   pins, and PyPI has no `lgpio` build for Python 3.13.
2. **Lets your venv see system packages** (`include-system-site-packages = true`
   in its `pyvenv.cfg`), so it can import the apt-installed `lgpio`. This needs
   a venv made from the system Python. If yours isn't, the command tells you
   how to recreate it.
3. **Turns on 1-wire**, which DS18B20 temperature probes use.
4. **Adds you to the `gpio` group**, so you can use the pins without sudo.

If 1-wire or the `gpio` group was changed, reboot (or log out and back in) and
run `simmate-lab setup` again to check everything.

## Stirring Hot Plate

The `StirringHotPlate` class provides a single interface for managing a
hot plate with a magnetic stirrer and a temperature probe. It uses a
`TimeProportional` controller to manage the heater SSR based on the
temperature probe readings.

### Example Usage

```python
from simmate.apps.lab_automation.devices import StirringHotPlate

# Initialize the hot plate with GPIO pins
# stirrer_pins: (forward, backward)
# heater_pin: SSR control pin
plate = StirringHotPlate(
    "Hotplate 1",
    stirrer_pins=(23, 24),
    heater_pin=16,
)

# Set the target stirrer speed (-1.0 to 1.0, where negative spins backward)
plate.set_stir_speed(0.5)

# Set the target temperature in Celsius
plate.set_temperature(60.0)

# Run the control loop to maintain temperature
try:
    while True:
        current_temp = plate.update()
        print(f"Temperature: {current_temp:.1f} °C")
except KeyboardInterrupt:
    print("Stopping...")
finally:
    # Always stop the device when finished
    plate.stop()
```

### Tracking with a Simmate server

A hot plate can also report to a Simmate server, so its readings show up on
the Lab Automation dashboard (`/apps/lab_automation/`) and in the data explorer.
The device (e.g. a Raspberry Pi) talks to the server's API using an API key, so
it never needs access to the database itself.

**1. Point the Pi at your server.** Install simmate on the Pi and run
`simmate-lab setup` (see [Raspberry Pi Setup](#raspberry-pi-setup)). Then add
your server and API key (found on your **Profile** page) to
`~/simmate/settings.yaml` on the Pi. Save each hot plate's wiring there too,
keyed by its name, so you don't have to give the pins every time:

```yaml
client:
  host: https://simmate.example.com
  api_key: your-api-key

lab_automation:
  hotplates:
    Hotplate 1:
      stirrer_pins: [23, 24]  # forward, backward
      heater_pin: 16
      temp_sensor_id: 28-0123456789ab  # optional (defaults to the first probe found)
```

One Pi can run several hot plates (each with its own `simmate-lab hotplate start`)
by listing each one under `hotplates`.

!!! note
    Only staff users can run devices for now.

**2. Start the hot plate.** Give it a unique name. The device is created on the
server the first time a name is used:

```bash
simmate-lab hotplate start "Hotplate 1" --temperature 60 --stir-speed 0.5
```

The wiring can also be given here (`--stirrer-pins 23 24 --heater-pin 16
--temp-sensor-id ...`), which overrides what is in your settings.

This runs until it is stopped (or for `--total-time` seconds). Every 5 seconds
(`--sync-interval`) the hot plate saves a reading and checks the server for its
current targets. If a target is left out, the heater stays off and the stirrer
stays still.

To run the hot plate without a server (e.g. for testing the wiring), add
`--offline`. Nothing is recorded, but the temperature is still logged every 10
seconds.

**3. Change targets or stop it.** Changes to the hot plate's `target_temperature`
or `target_stir_speed` on the server are picked up at the next sync. The easiest
way to change them is from the hot plate's card in the web UI (on the Lab
Automation dashboard or the hot plate's own page). For its owner, or a
superuser, the card has a **Controls** button that opens a sidebar with heater
and stirrer switches, a target temperature, and a stir speed and direction.
This button only shows while the hot plate is online with remote control on.
The card's **Stop Hot Plate** button works even with remote control off. To
stop it from the command line on any computer:

```bash
simmate-lab hotplate stop "Hotplate 1"
```

Pressing `ctrl+c` (or a `SIGTERM`, e.g. from systemd) on the Pi also stops it.
Either way, the heater and stirrer are turned off first.

To make sure nobody changes the targets from the server, add
`--no-remote-control` when starting. The hot plate then keeps the targets it was
started with, and the server's targets are overwritten with the hot plate's at
every sync. It is still tracked as usual, and it can still be stopped from the
server.

#### What gets recorded

Each device has a row in the **Stirring Hot Plates** table with its wiring,
targets, owner, and status. Its `updated_at` is its heartbeat, so a device that
is still marked as running but hasn't synced in over a minute shows as
**Offline**.

Readings go to the **Stirring Hot Plate Readings** table. Each one has the
temperature, target temperature, stir speed, and heater duty (the fraction of
time the heater was on since the previous reading). Readings can be downloaded
from the data explorer with `?format=csv`.

#### When the server can't be reached

The hot plate keeps running on its current targets and holds on to its
readings. Once it reconnects, it sends them all with their original
timestamps. While it is offline, it can't be stopped through the server, so
use `ctrl+c` on the Pi.

From Python, `simmate-lab hotplate start` is the same as:

```python
plate = StirringHotPlate("Hotplate 1")  # wiring from your settings
plate.start(temperature=60, stir_speed=0.5)
```
