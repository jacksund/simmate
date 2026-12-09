import platform
import threading
import time
from datetime import UTC, datetime

import requests
from gpiozero import BadPinFactory, DigitalOutputDevice, Motor

from simmate.apps.lab_automation.controllers import Controller, TimeProportional
from simmate.apps.lab_automation.sensors.temperature import DS18B20
from simmate.config import settings
from simmate.utils import handle_sigterm, logger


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

    # Run control loop
    try:
        while True:
            temp = plate.update()
            print(f"Current Temp: {temp}°C")
    finally:
        plate.stop()
    ```

    The wiring can also be saved in your simmate settings (keyed by the hot
    plate's name), so only the name is needed:
    ```yaml
    lab_automation:
      hotplates:
        Hotplate 1:
          stirrer_pins: [23, 24]
          heater_pin: 16
    ```

    Or let the hot plate run its own control loop with `start`, which reports
    to a Simmate server so its readings show up in the web UI (unless
    `offline=True`). This is what `simmate-lab hotplate start` calls:
    ```python
    plate = StirringHotPlate("Hotplate 1")  # wiring from settings
    plate.start(temperature=50.0, stir_speed=0.5)
    ```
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
        self.heater = DigitalOutputDevice(heater_pin)
        self.temp_sensor = DS18B20(temp_sensor_id)

        self.stir_speed = 0
        """
        The stirrer speed that was last set (from -1.0 to 1.0).
        """

        self.temperature = None
        """
        The temperature (in °C) from the latest `update`.
        """

        # Use TimeProportional for the heater since it's an SSR.
        # Default proportional band and cycle time are reasonable for small
        # lab heaters, but may need tuning.
        self.temp_controller = temp_controller or TimeProportional(
            setpoint=0,
            proportional_band=20,
            cycle_time=4,
        )

    def set_stir_speed(self, speed: float):
        """
        Sets the stirrer speed.

        Args:
            speed: A value between -1.0 and 1.0. Positive values spin forward,
                negative values spin backward. 0 stops the stirrer.
        """
        logger.info(f"Setting stirrer speed to {speed}")
        self.stir_speed = speed
        if speed == 0:
            self.stirrer.stop()
        elif speed > 0:
            self.stirrer.forward(speed)
        else:
            self.stirrer.backward(abs(speed))

    def set_temperature(self, temperature: float | None):
        """
        Sets the target temperature for the hot plate.

        Args:
            temperature: The target temperature in Celsius. None turns the
                heater off.
        """
        if temperature is None:
            logger.info("Turning heater off (no target temperature)")
        else:
            logger.info(f"Setting target temperature to {temperature}°C")
        self.temp_controller.setpoint = temperature

    def update(self) -> float:
        """
        Updates the heater state based on the current temperature.
        This should be called frequently in a loop to maintain stable
        temperature control.

        Returns:
            The current temperature in Celsius.
        """
        current_temp, _ = self.temp_sensor.get_temperature()
        self.temperature = current_temp

        # without a target temperature, the heater stays off
        if self.temp_controller.setpoint is None:
            output = 0
        else:
            output = self.temp_controller.eval(current_temp)

        if output > 0 and not self.heater.is_active:
            logger.info("Heater turned ON")
            self.heater.on()
        elif output <= 0 and self.heater.is_active:
            logger.info("Heater turned OFF")
            self.heater.off()

        return current_temp

    def stop(self):
        """
        Stops both the stirrer and the heater immediately.
        """
        logger.info("Stopping stirrer and heater")
        self.stirrer.stop()
        self.heater.off()

    def start(
        self,
        temperature: float = None,
        stir_speed: float = 0,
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

        Every `sync_interval`, the hot plate sends a reading to the server and
        gets back its current targets. So changing the targets on the server
        (e.g. `target_temperature` of the `StirringHotPlate` table) updates
        the running hot plate, and setting its `shutdown_flag` stops it.
        With `remote_control=False`, target changes from the server are
        ignored, but the server can still stop the hot plate.

        If the server can't be reached, the hot plate keeps running on its
        current targets and keeps its readings until it reconnects.

        With `offline=True`, nothing is sent to the server (and no server is
        needed). Either way, the temperature is logged every 10 seconds.

        The hot plate is found on the server by its `name`, and it is created
        there if it is new.

        Args:
            temperature: The starting target temperature in Celsius. None
                keeps the heater off.
            stir_speed: The starting stirrer speed (between -1.0 and 1.0).
            total_time: The time (in seconds) to run before stopping. If
                None, it runs until it is stopped.
            offline: Whether to run without a Simmate server. When True,
                `sync_interval` and `remote_control` are not used.
            sync_interval: The time (in seconds) between each sync with the
                server. One reading is saved per sync.
            remote_control: Whether to apply target changes made on the
                server. When False, the hot plate keeps the targets it was
                started with.
            update_interval: The time (in seconds) between each update of
                the heater control loop.
        """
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

        self.set_temperature(temperature)
        self.set_stir_speed(stir_speed)

        self._ticks = 0
        self._heater_ticks = 0
        self._lost_connection = False
        unsent_readings = []
        stop_event = threading.Event()

        # The server is synced in a background thread so that a slow or failed
        # request never pauses the heater control loop (e.g. leaving the
        # heater on while waiting on a timeout).
        if not offline:

            def sync_loop():
                while not stop_event.wait(sync_interval):
                    targets = self._sync(session, sync_url, unsent_readings, "Running")
                    if not targets:
                        continue  # server unreachable, so keep the current targets
                    if targets["shutdown_flag"]:
                        logger.info("Stop requested by the server.")
                        stop_event.set()
                        return
                    if not remote_control:
                        continue  # targets are only set on this device
                    if targets["target_temperature"] != self.temp_controller.setpoint:
                        self.set_temperature(targets["target_temperature"])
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
                # turn off the hardware before anything else
                self.stop()
                if not offline:
                    stop_event.set()
                    sync_thread.join()
                    self._sync(session, sync_url, unsent_readings, final_status)
                    if unsent_readings:
                        logger.warning(
                            f"{len(unsent_readings)} readings could not be sent "
                            "to the server."
                        )
                logger.info(f"'{self.name}' finished with status '{final_status}'.")

    def _sync(
        self,
        session: requests.Session,
        sync_url: str,
        unsent_readings: list[dict],
        status: str,
    ) -> dict | None:
        """
        Adds a new reading to `unsent_readings`, then sends all unsent
        readings and the given status to the server. Used by `start`.

        Returns:
            The hot plate's current targets & `shutdown_flag` from the server,
            or None if the server couldn't be reached (in which case the
            readings are kept for the next sync).
        """
        # NOTE: the control loop may count a tick between these lines, which
        # only slightly skews the heater duty.
        heater_duty = self._heater_ticks / self._ticks if self._ticks else None
        self._ticks = 0
        self._heater_ticks = 0

        unsent_readings.append(
            dict(
                timestamp=datetime.now(UTC).isoformat(),
                temperature=self.temperature,
                target_temperature=self.temp_controller.setpoint,
                stir_speed=self.stir_speed,
                heater_duty=heater_duty,
            )
        )

        try:
            response = session.post(
                sync_url,
                json=dict(status=status, readings=unsent_readings),
                timeout=10,
                allow_redirects=False,
            )
            response.raise_for_status()
            targets = response.json()  # fails if we were sent to the login page
        except requests.exceptions.RequestException as error:
            if not self._lost_connection:
                logger.warning(
                    f"Lost connection to the server ({error}). The hot plate "
                    "keeps running on its current targets and will send its "
                    "readings once it reconnects."
                )
                self._lost_connection = True
            return None

        if self._lost_connection:
            logger.info(
                f"Reconnected to the server and sent {len(unsent_readings)} readings."
            )
            self._lost_connection = False
        unsent_readings.clear()
        return targets
