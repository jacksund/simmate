import csv
import platform
import threading
import time
from collections import deque
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path

import requests
from django.utils.text import slugify
from gpiozero import BadPinFactory, DigitalOutputDevice, Motor

from simmate.apps.lab_automation.controllers import Controller, TimeProportional
from simmate.apps.lab_automation.error_handlers import (
    HeatingWhileOff,
    NotHeating,
    NoValidTemperature,
    StirringHotPlateErrorHandler,
    SuddenTemperatureDrop,
    TemperatureOffTarget,
)
from simmate.apps.lab_automation.sensors.temperature import DS18B20
from simmate.config import settings
from simmate.utils import get_directory, handle_sigterm, logger


class StirringHotPlate:
    """
    A unified interface for a stirring hot plate equipped with a magnetic
    spinner, a heating element controlled via an SSR, and a DS18B20
    temperature probe.

    This class combines a `Motor` for stirring, a `DigitalOutputDevice` for
    heating (via SSR), and a `DS18B20` sensor for closed-loop temperature
    control using a `Controller` (defaulting to `TimeProportional`).

    Example:
    ```python
    from simmate.apps.lab_automation.devices import StirringHotPlate

    # Initialize with GPIO pins
    plate = StirringHotPlate(
        "Hotplate 1",
        stirrer_pins=(23, 24),
        heater_pin=16,
    )

    # Set targets
    plate.set_stir_speed(0.5)
    plate.set_temperature(50.0)

    # Optionally, stir in bursts (here 5 s every minute, alternating direction)
    plate.set_stir_cycle(on_time=5, off_time=55, alternate=True)

    # Run control loop
    try:
        while True:
            temp = plate.update()
            print(f"Current Temp: {temp}°C")
    finally:
        plate.stop()
    ```

    Each update also checks for hardware failures (e.g. the probe fell out of
    the bath) using the `error_handlers`. When one is found, the heater turns off
    and stays off until a new target temperature is set. The stirrer stays on.
    Some of these checks are only warnings (e.g. the temperature is far from its
    target), which change nothing and clear on their own.

    The wiring can also be saved in your simmate settings (keyed by the hot
    plate's name), so only the name is needed:
    ```yaml
    lab_automation:
      hotplates:
        Hotplate 1:
          stirrer_pins: [23, 24]
          heater_pin: 16
    ```

    Or let the hot plate run its own control loop with `start`, which saves
    its readings to CSV files and reports to a Simmate server so they show up
    in the web UI (unless `offline=True`). This is what `simmate-lab hotplate
    start` calls:
    ```python
    plate = StirringHotPlate("Hotplate 1")  # wiring from settings
    plate.start(temperature=50.0, stir_speed=0.5)
    ```
    """

    stir_ramp_time: float = 2
    """
    The time (in seconds) that the stirrer takes to go from stopped to full
    speed. All speed changes are ramped at this rate because abrupt ones
    (especially reversing at full speed) strain the motor & its driver and can
    throw the stir bar.
    """

    max_unsent_readings: int = 100_000
    """
    The most readings to hold in memory while the server can't be reached (about
    6 days of readings at the default `sync_interval`, or 35 MB). Past this, the
    oldest ones are dropped and are only in the CSV files.
    """

    sync_batch_size: int = 1_000
    """
    The most readings to send to the server in one sync. This keeps each request
    small after a long outage, because servers reject ones that are too large.
    """

    error_handlers: list[StirringHotPlateErrorHandler] = [
        HeatingWhileOff(),
        NoValidTemperature(),
        SuddenTemperatureDrop(),
        NotHeating(),
        TemperatureOffTarget(),
    ]
    """
    The checks for hardware failures, with the most serious first. Once one of
    them finds an error, only the ones before it are still checked. Warnings (see
    `is_warning`) go last, and the first one found is kept in `warning`.
    """

    history_length: float = 900
    """
    How long (in seconds) to keep each sample in `history`. This must be longer
    than the time window of every error handler.
    """

    def __init__(
        self,
        name: str,
        stirrer_pins: tuple[int, int] = None,
        heater_pin: int = None,
        temp_sensor_id: str = None,
        temp_controller: Controller = None,
    ):
        """
        Initialize the stirring hot plate.

        Any wiring that isn't given (stirrer_pins, heater_pin, temp_sensor_id)
        is read from this hot plate's entry under `lab_automation.hotplates`
        in your simmate settings.

        Args:
            name: The unique name of the hot plate (e.g. "Hotplate 1"). This
                is its name on the Simmate server and its key in your settings.
            stirrer_pins: A tuple of (forward_pin, backward_pin) for the motor.
            heater_pin: The GPIO pin controlling the SSR for the heater.
            temp_sensor_id: The unique ID of the DS18B20 sensor. If None (and
                not in your settings), it auto-finds the first available sensor.
            temp_controller: The controller to use for the heater. If None,
                it defaults to a TimeProportional controller.
        """
        # Fill in any missing wiring from the settings file. For example:
        #   lab_automation:
        #     hotplates:
        #       Hotplate 1:
        #         stirrer_pins: [23, 24]
        #         heater_pin: 16
        #         temp_sensor_id: 28-0123456789ab
        # (`is None` checks are used because GPIO pin 0 is valid)
        config = settings.lab_automation.hotplates.get(name, {})
        unknown_keys = set(config) - {"stirrer_pins", "heater_pin", "temp_sensor_id"}
        if unknown_keys:
            raise ValueError(
                f"Unknown settings for '{name}' under `lab_automation.hotplates` "
                f"in {settings.settings_file}: {sorted(unknown_keys)}. The "
                "allowed keys are stirrer_pins, heater_pin, and temp_sensor_id."
            )
        if stirrer_pins is None:
            stirrer_pins = config.get("stirrer_pins")
        if heater_pin is None:
            heater_pin = config.get("heater_pin")
        if temp_sensor_id is None:
            temp_sensor_id = config.get("temp_sensor_id")
        if stirrer_pins is None or heater_pin is None:
            raise ValueError(
                f"Missing wiring for '{name}' (stirrer_pins={stirrer_pins}, "
                f"heater_pin={heater_pin}). Give both directly (e.g. "
                "`--stirrer-pins 23 24 --heater-pin 16`) or add them to this hot "
                f"plate under `lab_automation.hotplates` in {settings.settings_file}."
            )

        self.name = name
        self.stirrer_pins = stirrer_pins
        self.heater_pin = heater_pin
        # The first GPIO device loads gpiozero's pin backend, which fails
        # with a vague error when none is installed (e.g. lgpio on a Pi)
        try:
            self.stirrer = Motor(*stirrer_pins)
        except BadPinFactory as error:
            raise RuntimeError(
                "No GPIO backend found for gpiozero. On a Raspberry Pi, run "
                "`simmate-lab setup` to install one."
            ) from error
        # the time (in seconds) between each step when ramping the speed
        self.stirrer.source_delay = 0.1
        self.heater = DigitalOutputDevice(heater_pin)
        self.temp_sensor = DS18B20(temp_sensor_id)

        self.stir_speed = 0
        """
        The stirrer speed that was last set (from -1.0 to 1.0). The motor may
        still be ramping to it, or be paused or reversed by the stir cycle (its
        speed right now is `self.stirrer.value`).
        """

        self.stir_on_time = None
        """
        How long (in seconds) the stirrer runs in each cycle, or None if it
        stirs continuously. See `set_stir_cycle`.
        """

        self.stir_off_time = 0
        """
        How long (in seconds) the stirrer pauses after each run of the cycle.
        """

        self.stir_alternate = False
        """
        Whether the stirrer reverses direction every cycle.
        """

        self.temperature = None
        """
        The temperature (in °C) from the latest `update`, or None if the probe
        didn't give a valid reading.
        """

        self.history = deque()
        """
        A (time, temperature, heater_on) sample from each recent `update`, which
        the `error_handlers` use. It restarts when the heater is turned on.
        """

        self.error = None
        """
        The hardware failure that turned the heater off, as a dictionary with the
        `name` of its error handler and a `message`. None if there isn't one.
        """

        self.warning = None
        """
        A problem that only needs someone's attention (from an error handler with
        `is_warning`), in the same format as `error`. It is None once the problem
        goes away.
        """

        self.target_time = time.monotonic()
        """
        When (by `time.monotonic()`) the target temperature last changed.
        """

        # Use TimeProportional for the heater since it's an SSR. The integral
        # makes the bath settle on its target instead of a few degrees below it.
        # These defaults are reasonable for small lab heaters (they were picked
        # using simulated baths), but may need tuning.
        self.temp_controller = temp_controller or TimeProportional(
            setpoint=0,
            proportional_band=20,
            cycle_time=4,
            integral_time=1800,
        )

    def set_stir_speed(self, speed: float):
        """
        Sets the stirrer speed. The motor ramps to it in the background (see
        `stir_ramp_time`), slowing to a stop first when changing direction.

        The stir cycle (see `set_stir_cycle`) is kept, but it restarts with its
        stir time.

        Args:
            speed: A value between -1.0 and 1.0. Positive values spin forward,
                negative values spin backward. 0 stops the stirrer. When the
                cycle alternates, this is the direction of its first run.
        """
        if not -1 <= speed <= 1:
            raise ValueError(f"Stirrer speed must be from -1.0 to 1.0, not {speed}")
        logger.info(f"Setting stirrer speed to {speed}")
        self.stir_speed = speed
        self._run_stirrer()

    def set_stir_cycle(
        self,
        on_time: float | None,
        off_time: float = 0,
        alternate: bool = False,
    ):
        """
        Sets the stirrer to run in cycles: it stirs at `stir_speed` for
        `on_time`, pauses for `off_time`, and then starts again (reversing
        first, if `alternate`). For example, `set_stir_cycle(5, 55, True)` stirs
        for 5 s every minute and alternates direction, and
        `set_stir_cycle(30, 0, True)` stirs nonstop but reverses every 30 s.

        Ramping up and down counts toward each time, so the cycles stay on
        schedule. The cycle restarts with its stir time whenever this or
        `set_stir_speed` is called.

        Args:
            on_time: How long (in seconds) the stirrer runs in each cycle. None
                stirs continuously.
            off_time: How long (in seconds) the stirrer pauses after each run. 0
                goes straight into the next run.
            alternate: Whether to reverse direction every cycle.
        """
        if on_time is None:
            if off_time or alternate:
                raise ValueError("A pause or alternating direction needs an on_time")
            logger.info("Setting stirrer to run continuously")
        else:
            if on_time <= 0 or off_time < 0:
                raise ValueError(
                    "The stir cycle needs an on_time above 0 and an off_time of 0 "
                    f"or more, not {on_time} and {off_time}"
                )
            logger.info(
                f"Setting stir cycle to {on_time} s on, {off_time} s off"
                + (", alternating direction" if alternate else "")
            )
        self.stir_on_time = on_time
        self.stir_off_time = off_time
        self.stir_alternate = alternate
        self._run_stirrer()

    def _run_stirrer(self):
        """
        Runs the stirrer at `stir_speed` and on its stir cycle, from gpiozero's
        background thread. This replaces any ramp or cycle in progress. Used by
        `set_stir_speed` and `set_stir_cycle`.
        """
        speed = self.stir_speed
        on_time = self.stir_on_time
        off_time = self.stir_off_time
        alternate = self.stir_alternate
        step = self.stirrer.source_delay / self.stir_ramp_time

        def run():
            current = self.stirrer.value
            direction = 1
            # Each phase ends at a set time from the start of the first one, so
            # time spent ramping doesn't make the cycles drift
            phase_end = time.monotonic()
            while True:
                phases = [(direction * speed, on_time)]
                if off_time:
                    phases.append((0, off_time))
                for target, duration in phases:
                    while current != target:
                        if current < target:
                            current = min(current + step, target)
                        else:
                            current = max(current - step, target)
                        yield current
                    if not on_time or not speed:
                        return  # no cycle, so the motor holds this speed
                    # gpiozero only stops a source between values, so the speed
                    # is held by repeating it (rather than sleeping). This lets
                    # a new speed or `stop` take effect right away.
                    phase_end += duration
                    while time.monotonic() < phase_end:
                        yield current
                if alternate:
                    direction = -direction

        # gpiozero sets the motor to each value from a background thread, every
        # `source_delay` seconds
        self.stirrer.source = run()

    def set_temperature(self, temperature: float | None):
        """
        Sets the target temperature for the hot plate. If the heater was off,
        this also clears any `error` and resets the controller.

        Args:
            temperature: The target temperature in Celsius. None turns the
                heater off.
        """
        if temperature is None:
            logger.info("Turning heater off (no target temperature)")
        else:
            logger.info(f"Setting target temperature to {temperature}°C")
            if self.temp_controller.setpoint is None:
                # The old samples are from before the heater was turned on, so
                # they could set off the same error again. The history is
                # replaced (not cleared) because this can be called from another
                # thread while `update` is reading it.
                self.history = deque()
                self.error = None
                self.temp_controller.reset()
        self.target_time = time.monotonic()
        self.temp_controller.setpoint = temperature

    def update(self) -> float | None:
        """
        Updates the heater state based on the current temperature, and checks
        for hardware failures (see `error_handlers`). This should be called
        frequently in a loop to maintain stable temperature control.

        Returns:
            The current temperature in Celsius, or None if the probe didn't give
            a valid reading. The heater is off until it gives one again.
        """
        try:
            self.temperature, _ = self.temp_sensor.get_temperature()
        except RuntimeError:
            self.temperature = None

        # without a target or current temperature, the heater stays off
        if self.temp_controller.setpoint is None or self.temperature is None:
            output = 0
        else:
            output = self.temp_controller.eval(self.temperature)

        if output > 0 and not self.heater.is_active:
            logger.info("Heater turned ON")
            self.heater.on()
        elif output <= 0 and self.heater.is_active:
            logger.info("Heater turned OFF")
            self.heater.off()

        now = time.monotonic()
        history = self.history
        history.append((now, self.temperature, self.heater.is_active))
        while history[0][0] < now - self.history_length:
            history.popleft()

        current_error = self.error  # the sync thread can clear this at any time
        warning = None
        for handler in self.error_handlers:
            if current_error and current_error["name"] == handler.name:
                break  # only more serious errors can replace the current one
            if handler.is_warning and warning:
                continue  # only the first warning is kept
            message = handler.check(self)
            if not message:
                continue
            if handler.is_warning:
                # The first message is kept while the warning lasts, so that it
                # matches the one the user was emailed
                if self.warning and self.warning["name"] == handler.name:
                    warning = self.warning
                else:
                    warning = dict(name=handler.name, message=message)
                    logger.warning(f"{handler.name}: {message}")
                continue
            # This is set before the heater is turned off, so that the sync
            # thread never sees a missing target without its error
            self.error = dict(name=handler.name, message=message)
            correction = handler.correct(self)
            self.heater.off()
            logger.error(f"{handler.name}: {message} {correction}")
            break

        if self.warning and not warning:
            logger.info(f"{self.warning['name']} cleared")
        self.warning = warning

        return self.temperature

    def stop(self):
        """
        Stops both the stirrer and the heater immediately (without ramping).
        """
        logger.info("Stopping stirrer and heater")
        self.stirrer.source = None  # cancels any ramp in progress
        self.stirrer.stop()
        self.heater.off()

    def start(
        self,
        temperature: float = None,
        stir_speed: float = 0,
        stir_on_time: float = None,
        stir_off_time: float = 0,
        stir_alternate: bool = False,
        total_time: float = None,
        offline: bool = False,
        sync_interval: float = 5,
        remote_control: bool = True,
        update_interval: float = 0.25,
    ):
        """
        Runs the hot plate until it is stopped (ctrl+c, SIGTERM,
        `simmate-lab hotplate stop`, or `total_time`), while reporting to a
        Simmate server. The server is set by `client.host` and `client.api_key`
        in your simmate settings.

        Every `sync_interval`, the hot plate takes a reading and saves it to a
        CSV file. There is one file per day (by UTC date), and "Hotplate 1" has
        its files in `~/simmate/lab_automation/stirring_hot_plates/hotplate-1/`.

        The hot plate then sends the reading to the server and gets back its
        current targets. So changing the targets on the server (e.g.
        `target_temperature` or `stir_on_time` of the `StirringHotPlate` table)
        updates the running hot plate, and setting its `shutdown_flag` stops it. With
        `remote_control=False`, target changes from the server are ignored, but
        the server can still stop the hot plate.

        If the server can't be reached, the hot plate keeps running on its
        current targets and keeps its readings (up to `max_unsent_readings`)
        until it reconnects. Readings that are still unsent when the hot plate
        stops are only in the CSV files.

        If a hardware failure is found (see `error_handlers`), the heater turns
        off but everything else keeps running. The server is told about it, and
        the heater can be turned back on from there by setting a new target
        temperature. With `offline=True` or `remote_control=False`, the hot
        plate has to be restarted instead. Warnings are also sent to the server,
        but they don't change anything.

        With `offline=True`, nothing is sent to the server (and no server is
        needed), but readings are still saved to the CSV files. Either way, the
        temperature is logged every 10 seconds.

        The hot plate is found on the server by its `name`, and it is created
        there if it is new.

        Args:
            temperature: The starting target temperature in Celsius. None
                keeps the heater off.
            stir_speed: The starting stirrer speed (between -1.0 and 1.0).
            stir_on_time: The starting stir cycle's run time in seconds (see
                `set_stir_cycle`). None stirs continuously.
            stir_off_time: The starting stir cycle's pause time in seconds.
            stir_alternate: Whether the starting stir cycle reverses direction
                every cycle.
            total_time: The time (in seconds) to run before stopping. If
                None, it runs until it is stopped.
            offline: Whether to run without a Simmate server. When True,
                `remote_control` is not used.
            sync_interval: The time (in seconds) between each reading. Each
                one is saved to the CSV file and then synced with the server
                (unless `offline`).
            remote_control: Whether to apply target changes made on the
                server. When False, the hot plate keeps the targets it was
                started with.
            update_interval: The time (in seconds) between each update of
                the heater control loop.
        """
        # This comes first so that a bad folder fails before anything is started
        # (names can have characters that aren't allowed in folders, like "/")
        readings_dir = get_directory(
            settings.config_directory
            / "lab_automation"
            / "stirring_hot_plates"
            / slugify(self.name, allow_unicode=True)
        )

        if not offline:
            server_url = settings.client.host.rstrip("/")
            session = requests.Session()
            if settings.client.api_key:
                session.headers.update(
                    {"Authorization": f"Token {settings.client.api_key}"}
                )

            # Register with the server. Unlike later syncs, failures here raise
            # an error because there is no point in starting if the server
            # can't be reached or won't accept us.
            response = session.post(
                f"{server_url}/apps/lab_automation/stirring_hot_plates/start/",
                json=dict(
                    name=self.name,
                    stirrer_pins=list(self.stirrer_pins),
                    heater_pin=self.heater_pin,
                    temp_sensor_id=self.temp_sensor.device_id,
                    computer_system=platform.node(),
                    target_temperature=temperature,
                    target_stir_speed=stir_speed,
                    stir_on_time=stir_on_time,
                    stir_off_time=stir_off_time,
                    stir_alternate=stir_alternate,
                    remote_control=remote_control,
                ),
                timeout=10,
                # unauthenticated requests are redirected to the login page
                allow_redirects=False,
            )
            if response.is_redirect:
                raise PermissionError(
                    f"Not logged in to {server_url}. Check that `client.api_key` "
                    "is set in your simmate settings."
                )
            if not response.ok:
                raise RuntimeError(
                    f"Failed to start '{self.name}' on {server_url} "
                    f"({response.status_code}): {response.text}"
                )
            sync_url = (
                f"{server_url}/apps/lab_automation/stirring_hot_plates/"
                f"{response.json()['id']}/sync/"
            )
            logger.info(f"Started '{self.name}' on {server_url}")
            if not remote_control:
                logger.info(
                    "Remote control is off. Target changes on the server are ignored."
                )
        else:
            logger.info(f"Started '{self.name}' offline (nothing is sent to a server)")
        logger.info(f"Saving readings to {readings_dir}")

        self.set_temperature(temperature)
        # the cycle is set first, so that the stirrer starts on it
        self.set_stir_cycle(stir_on_time, stir_off_time, stir_alternate)
        self.set_stir_speed(stir_speed)

        self._ticks = 0
        self._heater_ticks = 0
        self._lost_connection = False
        self._failed_save = False
        self.history = deque()
        self.error = None
        self.warning = None
        self._reported_error = None  # the last `error` that the server knows of
        # drops the oldest readings once it is full
        unsent_readings = deque(maxlen=self.max_unsent_readings)
        stop_event = threading.Event()

        # Readings are saved & synced in a background thread so that a slow disk
        # or a slow/failed request never pauses the heater control loop (e.g.
        # leaving the heater on while waiting on a timeout).
        def sync_loop():
            while not stop_event.wait(sync_interval):
                reading = self._take_reading(readings_dir)
                if offline:
                    continue
                unsent_readings.append(reading)
                targets = self._sync(session, sync_url, unsent_readings, "Running")
                if stop_event.is_set():
                    return  # stopped during the sync, so don't apply targets
                if not targets:
                    continue  # server unreachable, so keep the current targets
                if targets["shutdown_flag"]:
                    logger.info("Stop requested by the server.")
                    stop_event.set()
                    return
                if not remote_control:
                    continue  # targets are only set on this device
                # If an error was found during the sync, the server didn't know
                # about it yet and may have sent back the target from before it.
                # (the setpoint is checked first because `update` changes it last)
                if (
                    targets["target_temperature"] != self.temp_controller.setpoint
                    and self.error is self._reported_error
                ):
                    self.set_temperature(targets["target_temperature"])
                # (`get` so that an older server without stir cycles still works)
                stir_cycle = (
                    targets.get("stir_on_time"),
                    targets.get("stir_off_time", 0),
                    targets.get("stir_alternate", False),
                )
                if stir_cycle != (
                    self.stir_on_time,
                    self.stir_off_time,
                    self.stir_alternate,
                ):
                    self.set_stir_cycle(*stir_cycle)
                if targets["target_stir_speed"] != self.stir_speed:
                    self.set_stir_speed(targets["target_stir_speed"])

        sync_thread = threading.Thread(target=sync_loop, daemon=True)
        sync_thread.start()

        start_time = time.monotonic()
        last_log_time = 0
        final_status = "Stopped"
        # SIGTERM (e.g. from systemd) is treated the same as ctrl+c so that
        # the hardware is always turned off
        with handle_sigterm():
            try:
                while not stop_event.is_set():
                    current_time = time.monotonic()
                    elapsed_time = current_time - start_time
                    if total_time and elapsed_time > total_time:
                        logger.info("Total run time reached.")
                        break

                    self.update()
                    self._ticks += 1
                    self._heater_ticks += self.heater.is_active

                    if current_time - last_log_time >= 10:
                        if self.temperature is None:
                            status_msg = "Status: no valid temperature"
                        else:
                            status_msg = f"Status: {self.temperature:.2f}°C"
                        if total_time:
                            status_msg += f" ({elapsed_time:.1f}/{total_time}s)"
                        logger.info(status_msg)
                        last_log_time = current_time

                    time.sleep(update_interval)
            except KeyboardInterrupt:
                logger.warning("Run interrupted by user.")
            except Exception:
                final_status = "Failed"
                raise
            finally:
                # keep the sync thread from setting new targets, then turn off
                # the hardware before anything else
                stop_event.set()
                self.stop()
                sync_thread.join()
                self.warning = None  # nothing is running, so it no longer applies
                reading = self._take_reading(readings_dir)
                if not offline:
                    unsent_readings.append(reading)
                    # send everything that is left, unless the server is down
                    while unsent_readings:
                        if not self._sync(
                            session, sync_url, unsent_readings, final_status
                        ):
                            logger.warning(
                                f"{len(unsent_readings)} readings could not be "
                                f"sent to the server. See {readings_dir} for all "
                                "readings."
                            )
                            break
                logger.info(f"'{self.name}' finished with status '{final_status}'.")

    def _take_reading(self, readings_dir: Path) -> dict:
        """
        Takes a new reading and adds it to today's CSV file. Used by `start`.

        Returns:
            The reading, in the format that the server expects.
        """
        # NOTE: the control loop may count a tick between these lines, which
        # only slightly skews the heater duty.
        heater_duty = self._heater_ticks / self._ticks if self._ticks else None
        self._ticks = 0
        self._heater_ticks = 0

        now = datetime.now(UTC)
        reading = dict(
            timestamp=now.isoformat(timespec="milliseconds"),
            temperature=self.temperature,
            target_temperature=self.temp_controller.setpoint,
            stir_speed=self.stir_speed,
            stir_on_time=self.stir_on_time,
            stir_off_time=self.stir_off_time,
            stir_alternate=self.stir_alternate,
            heater_duty=heater_duty,
        )

        # A bad disk (e.g. a full SD card) must not end the sync thread, because
        # the heater would keep running without any way to stop it remotely.
        try:
            with open(readings_dir / f"{now.date()}.csv", "a", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=reading.keys())
                if file.tell() == 0:  # new file
                    writer.writeheader()
                writer.writerow(reading)
            self._failed_save = False
        except OSError as error:
            if not self._failed_save:
                logger.warning(
                    f"Failed to save a reading to {readings_dir} ({error}). The "
                    "hot plate keeps running and will keep trying to save new ones."
                )
                self._failed_save = True

        return reading

    def _sync(
        self,
        session: requests.Session,
        sync_url: str,
        unsent_readings: deque[dict],
        status: str,
    ) -> dict | None:
        """
        Sends the oldest unsent readings (up to `sync_batch_size`) and the given
        status to the server. Sent readings are removed from `unsent_readings`.
        Used by `start`.

        The current `error` is only sent when the server doesn't have it yet.
        Otherwise, an old error could undo someone turning the heater back on.
        The current `warning` is always sent, because it doesn't change anything.

        Returns:
            The hot plate's current targets & `shutdown_flag` from the server,
            or None if the server couldn't be reached (in which case the
            readings are kept for the next sync).
        """
        batch = list(islice(unsent_readings, self.sync_batch_size))
        data = dict(status=status, readings=batch, warning=self.warning)
        error = self.error  # this can change during the request
        if error is not self._reported_error:
            data["error"] = error

        try:
            response = session.post(
                sync_url,
                json=data,
                timeout=10,
                allow_redirects=False,
            )
            response.raise_for_status()
            targets = response.json()  # fails if we were sent to the login page
        except requests.exceptions.RequestException as exception:
            if not self._lost_connection:
                logger.warning(
                    f"Lost connection to the server ({exception}). The hot plate "
                    "keeps running on its current targets and will send its "
                    "readings once it reconnects."
                )
                self._lost_connection = True
            return None

        if self._lost_connection:
            logger.info(
                f"Reconnected to the server. Sending {len(unsent_readings)} unsent "
                "readings."
            )
            self._lost_connection = False
        for _ in batch:
            unsent_readings.popleft()
        self._reported_error = error
        return targets
