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
temperature probe readings. Its integral (`integral_time=1800`) makes the bath
settle on its target rather than a few degrees below it. To use other settings,
pass your own controller with `temp_controller=...` (see
[Controllers](controllers.md)).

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

# Set the target stirrer speed (-1.0 to 1.0, where negative spins backward).
# The motor ramps to it in the background.
plate.set_stir_speed(0.5)

# Set the target temperature in Celsius
plate.set_temperature(60.0)

# Optionally, stir in bursts: 5 s every minute, alternating direction
plate.set_stir_cycle(on_time=5, off_time=55, alternate=True)

# Run the control loop to maintain temperature
try:
    while True:
        current_temp = plate.update()  # None if the probe isn't working
        print(f"Temperature: {current_temp} °C")
except KeyboardInterrupt:
    print("Stopping...")
finally:
    # Always stop the device when finished
    plate.stop()
```

Speed changes are gradual, because abrupt ones (especially reversing at full
speed) strain the motor and can throw the stir bar. By default, the stirrer takes
2 seconds to go from stopped to full speed, so a full reversal takes 4 seconds.
Change `plate.stir_ramp_time` to adjust this. `plate.stop()` skips the ramp and
cuts the motor immediately.

### Stir cycles

By default, the stirrer runs continuously. To stir in bursts or to alternate
direction, set a stir cycle. The stirrer runs at its stir speed for `on_time`
seconds, pauses for `off_time` seconds, and then starts again. With
`alternate=True`, it reverses direction every cycle, starting in the direction of
its stir speed.

| Pattern | Settings | Used for |
| --- | --- | --- |
| Continuous | `set_stir_cycle(None)` (the default) | Everyday stirring |
| Pulse | `set_stir_cycle(5, 55)` | Gentle, occasional mixing (5 s every minute) |
| Pulse & alternate | `set_stir_cycle(5, 55, alternate=True)` | Crystal growth and other setups that should be disturbed as little as possible |
| Reverse every 30 s | `set_stir_cycle(30, 0, alternate=True)` | Breaking up vortexes, and mixing suspensions or viscous liquids |

Some things to keep in mind:

- Ramping up and down counts toward each time, so the cycles stay on schedule
  (5 s on and 55 s off starts once every minute). At full speed, stopping takes
  2 seconds and reversing takes 4, so a short `on_time` at a high speed may never
  reach full speed.
- The cycle restarts with its stir time whenever the speed or the cycle changes.
- The cycle is timed on the Pi, so it keeps running while the server can't be
  reached.

From the command line, give the cycle when starting:

```bash
simmate-lab hotplate start "Hotplate 1" --stir-speed 0.2 --stir-on-time 5 --stir-off-time 55 --stir-alternate
```

### Error handling

While it runs, the hot plate checks for hardware failures using error handlers.
These are like the error handlers of workflows, and they are named after what the
hot plate can see going wrong. Several causes often look the same. For example, a
hot plate that is unplugged and a probe that isn't in the bath both look like a
heater that does nothing.

| Error | Found when | Possible causes |
| --- | --- | --- |
| `HeatingWhileOff` | The heater is off for 10 minutes, but the temperature rises by at least 2.5 °C in each half of that time | Relay (SSR) stuck on, or an exothermic reaction |
| `NoValidTemperature` | The probe gives no valid reading for 10 seconds | Probe unplugged or broken, or its wiring is loose or shorted |
| `SuddenTemperatureDrop` | The temperature falls by at least 10 °C within a minute | Probe fell out of the bath, bath spilled, or a lot of cold liquid was added |
| `NotHeating` | The heater is on for at least 90% of 10 minutes, but the temperature rises by less than 2 °C | Hot plate unplugged or turned off, relay broken, probe not in the bath, or bath too large |
| `TemperatureOffTarget` (warning) | The target hasn't changed for 10 minutes, but the temperature is more than 5 °C from it and got less than 1 °C closer over that time | Below target: hot plate unplugged or turned off, relay broken, probe slipping out of the bath, or bath too large. Above target: relay stuck on, or an exothermic reaction |

When an error is found, **the heater turns off and stays off**. The stirrer and
readings keep going. If the hot plate is [tracked by a
server](#tracking-with-a-simmate-server), the error is also shown in the web UI
and emailed to the hot plate's owner (if [email is set up on the
server](../../full_guides/website/setup_and_config.md#email-settings)).

To clear an error, fix the problem and then turn the heater back on with the hot
plate's controls in the web UI (or with `plate.set_temperature(...)` in Python).
With `--offline` or `--no-remote-control`, restart the hot plate instead.

`TemperatureOffTarget` is only a **warning**, so the hot plate keeps running as is.
It shows in the web UI and is emailed once when it starts. It then clears by itself
once the temperature is back within 4 °C of the target (or is getting closer). It
is often the first sign of a slow failure. For example, if the hot plate is
unplugged once its bath is hot, the bath cools slowly while the heater is only
partly on, so it can take 30 minutes or more for `NotHeating` to find it. It also
warns about a stuck relay within a few minutes, long before `HeatingWhileOff`.

!!! danger
    The Pi can't cut the power if the hot plate's relay is stuck on, which is how
    relays (SSRs) usually fail. For `HeatingWhileOff`, unplug the hot plate from
    the wall. This error also takes over 10 minutes to show up, so don't rely on
    it for safety. Add a separate thermal cutoff to any hot plate that runs
    unattended.

Some things to keep in mind:

- The checks can have false alarms. Melting a large solid or ice bath can look
  like `NotHeating`, because the temperature stays flat while it melts.
- A target that the hot plate can only just reach can also look like
  `NotHeating`, because the heater ends up fully on while the bath creeps up.
- `TemperatureOffTarget` waits 10 minutes after each target change, so it can't
  find problems right after one.
- A probe that falls out of a bath near room temperature may not drop by 10 °C. It
  is then found by `NotHeating`, after about 10 minutes.
- Stirring failures can't be found, because the motor doesn't report its speed.

#### Changing the checks

The limits are attributes of each handler, so they can be changed with a subclass.
To add a new check, write a `check` method that returns a message when something is
wrong (and set `is_warning = True` if it should only alert someone). Then list the
handlers to use, with the most serious first and warnings last:

```python
from simmate.apps.lab_automation.devices import StirringHotPlate
from simmate.apps.lab_automation.error_handlers import (
    HeatingWhileOff,
    NotHeating,
    NoValidTemperature,
    StirringHotPlateErrorHandler,
    SuddenTemperatureDrop,
    TemperatureOffTarget,
)


class SlowNotHeating(NotHeating):
    window = 1200  # 20 minutes, for very large baths


class CloseToTarget(TemperatureOffTarget):
    tolerance = 3  # warn sooner, at 3 °C from the target


class TooHot(StirringHotPlateErrorHandler):
    max_temperature = 100

    def check(self, device) -> str | None:
        if device.temperature and device.temperature > self.max_temperature:
            return f"The bath is over {self.max_temperature} °C."


class MyHotPlate(StirringHotPlate):
    history_length = 1500  # must be longer than the longest window
    error_handlers = [
        HeatingWhileOff(),
        TooHot(),
        NoValidTemperature(),
        SuddenTemperatureDrop(),
        SlowNotHeating(),
        CloseToTarget(),
    ]
```

Other types of devices can have their own handlers by inheriting from
`DeviceErrorHandler`.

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
stays still. To start on a [stir cycle](#stir-cycles), add `--stir-on-time`,
`--stir-off-time`, and `--stir-alternate`.

To run the hot plate without a server (e.g. for testing the wiring), add
`--offline`. Readings are then only saved to [CSV files on the
Pi](#csv-files-on-the-pi).

**3. Change targets or stop it.** Changes to the hot plate's `target_temperature`,
`target_stir_speed`, or [stir cycle](#stir-cycles) on the server are picked up
at the next sync. The easiest way to change them is from the hot plate's card in
the web UI (on the Lab Automation dashboard or the hot plate's own page). While
it is running, its owner (or a superuser) sees a **Controls** button that opens a
sidebar with heater and stirrer switches, a target temperature, and a stir speed
and direction. Under **Pattern**, the stirrer can be switched from
**Continuous** to **Cycle**, which shows its stir and pause times and an
**Alternate direction** switch. The **Pulse**, **Pulse & alternate**, and
**Reverse every 30 s** buttons fill these in with one click (they don't change
the speed). The heater turns on from its switch or by setting a target
temperature. The stirrer only turns on from its switch, so while it is off, its
speed, direction, and pattern are just what it will start with. These controls
are locked while the hot plate is offline or has remote control off.

The sidebar also has a **Power Off** button, which works even when the other
controls are locked. It ends the program on the Pi, so the hot plate can only be
started again from there. To do the same from the command line on any computer:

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

#### Setting its location

A hot plate can be linked to one of the storage locations from the Inventory
Management app (e.g. a fume hood or bench). This is optional. To set it, open the
hot plate's page (**Details** on its card) and click **Update** at the top (staff
only). The location is then shown on the hot plate's card and page, and the hot
plate is listed in the **Equipment** tab of that location's page.

Locations are only set in the web UI, so moving a hot plate doesn't need any
changes on the Pi.

#### What gets recorded

Each device has a row in the **Stirring Hot Plates** table with its wiring,
targets, owner, status, and current [error](#error-handling) (if any). Its `updated_at` is its heartbeat, so a device that
is still marked as running but hasn't synced in over a minute shows as
**Offline**.

Readings go to the **Stirring Hot Plate Readings** table. Each one has the
temperature, target temperature, stir speed, stir cycle (`stir_on_time`,
`stir_off_time`, and `stir_alternate`), and heater duty (the fraction of time the
heater was on since the previous reading). The stir speed is the speed the
stirrer was set to, so during a cycle it doesn't show the pauses or reversals. This table isn't listed on the
data explorer's home page, so open it with **All Readings** on the hot plate's
page. Readings can be downloaded from there with `?format=csv`.

#### Archived readings

Each hot plate adds a reading every 5 seconds while it runs, which is about
0.1 GB a month in the database. To keep the database small, old readings can be
moved into parquet files every night (at 04:30) by the server's [scheduler](../../full_guides/compute/schedules.md).
Turn this on in the server's settings:

```yaml
lab_automation:
  archive_readings_after_days: 60
```

Readings are archived a whole month at a time, once all of the month is older
than this. So with 60 days, the database keeps the last 60 to 91 days of
readings. The hot plate's charts and the **Stirring Hot Plate Readings** table
only show what is still in the database.

Each month gets one file with the readings of every hot plate. These files are
saved on the server and, when `s3.bucket` is set, uploaded to the private
bucket (named `<bucket>-private`) under the same folder:

```text
~/simmate/lab_automation/archive/stirring_hot_plate_readings/
├── 2026-10.parquet
└── 2026-11.parquet
```

!!! warning
    Readings are deleted from the database once their file is saved, and the
    nightly database backups only go back a few days. Without `s3.bucket` (e.g.
    on Kubernetes, where the server's disk doesn't last), set it before turning
    archiving on, so that the files are kept somewhere safe.

The files have the same columns as the table (with `hot_plate_id` for which
hot plate each reading is from). To download them and load one hot plate's
readings:

```python
from pathlib import Path

import polars

from simmate.database.external_connectors.s3 import SimmatePrivateS3Bucket

folder = SimmatePrivateS3Bucket.sync_directory(
    Path.home() / "hot_plate_readings",
    "lab_automation/archive/stirring_hot_plate_readings",
)
df = (
    polars.scan_parquet(folder / "*.parquet")
    .filter(polars.col("hot_plate_id") == 1)
    .collect()
)
```

A month can also be loaded back into the database:

```python
from simmate.apps.lab_automation.models import StirringHotPlateReading

StirringHotPlateReading.load_archive(folder / "2026-11.parquet")
```

To archive right away (e.g. with a different number of days), run
`StirringHotPlateReading.archive_old(days=60)`.

#### CSV files on the Pi

The Pi also saves every reading to its own disk, including with `--offline`.
Each hot plate has a folder with one CSV file per day (by UTC date):

```text
~/simmate/lab_automation/stirring_hot_plates/
└── hotplate-1/
    ├── 2026-12-10.csv
    └── 2026-12-11.csv
```

The columns are the same as in the **Stirring Hot Plate Readings** table:
`timestamp` (in UTC), `temperature`, `target_temperature`, `stir_speed`,
`stir_on_time`, `stir_off_time`, `stir_alternate`, and `heater_duty`. (Files from
before the stir cycle columns were added only have the other columns. A file
from the day the Pi was updated can have both kinds of rows, so its newer rows
have more columns than its header.) To load a day of readings:

```python
from pathlib import Path

import polars

folder = Path.home() / "simmate/lab_automation/stirring_hot_plates/hotplate-1"
df = polars.read_csv(
    folder / "2026-12-11.csv",
    try_parse_dates=True,
    infer_schema_length=None,
)
```

Each file is about 1 MB for a full day. Files are never deleted
automatically, so clear out old ones if the Pi runs low on space.

#### When the server can't be reached

The hot plate keeps running on its current targets and holds on to its
readings. Once it reconnects, it sends them with their original timestamps, up
to 1,000 per sync. While it is offline, it can't be stopped through the server,
so use `ctrl+c` on the Pi.

Unsent readings are held in memory, up to 100,000 of them (about 6 days). After
that, the oldest ones are dropped. Dropped readings, and any that are still
unsent when the hot plate stops, never reach the server, but they are still in
the [CSV files on the Pi](#csv-files-on-the-pi).

From Python, `simmate-lab hotplate start` is the same as:

```python
plate = StirringHotPlate("Hotplate 1")  # wiring from your settings
plate.start(temperature=60, stir_speed=0.5)
```
