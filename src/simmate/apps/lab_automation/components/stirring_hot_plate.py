from datetime import timedelta

from django.utils import timezone

from simmate.website.data_explorer.components import TableComponent
from simmate.website.htmx.components import HtmxComponent

from ..models import StirringHotPlate, StirringHotPlateReading
from .sensors import get_sensor_figure


class StirringHotPlateCardComponent(HtmxComponent):
    """
    A live card for a single stirring hot plate, showing its status, targets,
    and charts of its temperature & stir speed over the last hour.

    The hot plate's owner (or a superuser) also gets a button to stop it and,
    while it is online with remote control on, a button that opens its
    controls in a sidebar (`StirringHotPlateControlsComponent`). Use the
    "lab_automation/stirring_hot_plate/card.html" template to show both.
    """

    template_name = "lab_automation/components/stirring_hot_plate_card.html"

    refresh_interval: str = "5s"

    hot_plate_id: int = None
    """
    The id of the `StirringHotPlate` to show. Set in the template tag, e.g.
    `{% htmx_component "stirring-hot-plate-card-component" hot_plate_id=1 %}`
    """

    history: timedelta = timedelta(hours=1)
    """
    How far back the charts go.
    """

    def get_context(self):
        ctx = super().get_context()

        hot_plate = StirringHotPlate.objects.select_related("owner").get(
            id=self.hot_plate_id
        )
        readings = list(
            hot_plate.readings.filter(timestamp__gte=timezone.now() - self.history)
            .order_by("timestamp")
            .values_list("timestamp", "temperature", "stir_speed", "target_temperature")
        )
        times = [timestamp for timestamp, _, _, _ in readings]
        temperatures = [temperature for _, temperature, _, _ in readings]
        # stir speeds are stored from -1 to 1, but shown as percentages
        stir_speeds = [
            stir_speed * 100 if stir_speed is not None else None
            for _, _, stir_speed, _ in readings
        ]
        target_stir_speed = hot_plate.target_stir_speed * 100

        # The device reports the targets it is using in each reading, so a
        # mismatch means it hasn't picked up a change made here yet
        if readings:
            _, _, latest_stir_speed, latest_target_temperature = readings[-1]
            temperature_syncing = (
                latest_target_temperature != hot_plate.target_temperature
            )
            stir_syncing = latest_stir_speed != hot_plate.target_stir_speed
        else:
            temperature_syncing = stir_syncing = False

        is_operator = hot_plate.is_operator(getattr(self.request, "user", None))

        ctx.update(
            hot_plate=hot_plate,
            current_temperature=temperatures[-1] if readings else None,
            current_stir_speed=stir_speeds[-1] if readings else None,
            target_stir_speed=target_stir_speed,
            temperature_syncing=temperature_syncing,
            stir_syncing=stir_syncing,
            can_control=(
                is_operator and hot_plate.remote_control and hot_plate.is_online
            ),
            can_stop=is_operator and hot_plate.status == "Running",
            temperature_figure=get_sensor_figure(
                x=times,
                y=temperatures,
                color="#dc3545",
                units="°C",
                target=hot_plate.target_temperature,
            ),
            stir_speed_figure=get_sensor_figure(
                x=times,
                y=stir_speeds,
                color="#6f42c1",
                units="%",
                decimals=0,
                target=target_stir_speed,
                value_range=(
                    (-100, 100)
                    if any(speed and speed < 0 for speed in stir_speeds)
                    else (0, 100)
                ),
            ),
        )
        return ctx

    def stop(self):
        """
        Asks the hot plate to stop at its next sync. Unlike target changes,
        this works even when remote control is off.
        """
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if not hot_plate.is_operator(getattr(self.request, "user", None)):
            self.action_error = "Only the hot plate's owner or a superuser can stop it."
            return
        # `update` (unlike `save`) leaves `updated_at` alone, which is the
        # device's heartbeat
        StirringHotPlate.objects.filter(id=hot_plate.id).update(shutdown_flag=True)


class StirringHotPlateControlsComponent(HtmxComponent):
    """
    The controls of a stirring hot plate, laid out like its front panel: a
    heater switch & target temperature, and a stirrer switch, speed, and
    direction. Shown in a sidebar that is opened from the hot plate's card
    (see "lab_automation/stirring_hot_plate/card.html").

    Only the hot plate's owner (or a superuser) can use them, and only while
    it is online with remote control on. Changes are picked up by the device
    at its next sync.

    Unlike the card, this does not refresh itself (which would wipe values as
    they are typed). It re-renders when the sidebar opens and after each
    change.
    """

    template_name = "lab_automation/components/stirring_hot_plate_controls.html"

    hot_plate_id: int = None
    """
    The id of the `StirringHotPlate` to control.
    """

    max_temperature: float = 125
    """
    The highest target temperature (in °C) that can be set from the web UI.
    DS18B20 probes only read up to 125 °C, so higher targets could never be
    reached.
    """

    def get_context(self):
        ctx = super().get_context()
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        target_stir_speed = hot_plate.target_stir_speed * 100
        ctx.update(
            hot_plate=hot_plate,
            target_stir_speed=abs(target_stir_speed),
            unavailable_reason=self._get_unavailable_reason(hot_plate),
            # The inputs keep what was last entered (e.g. the speed to restart
            # the stirrer at) and otherwise start from the saved targets
            temperature_setpoint=self.form_data.get(
                "temperature_setpoint", hot_plate.target_temperature
            ),
            stir_speed_setpoint=self.form_data.get(
                "stir_speed_setpoint",
                # the slider moves in steps of 5%
                5 * round(abs(target_stir_speed) / 5) or 50,
            ),
            stir_direction=self.form_data.get(
                "stir_direction",
                "reverse" if target_stir_speed < 0 else "forward",
            ),
        )
        return ctx

    def _get_unavailable_reason(self, hot_plate: StirringHotPlate) -> str | None:
        """
        Why the current user can't change the hot plate's targets right now
        (shown in place of the controls), or None if they can.
        """
        if not hot_plate.is_operator(getattr(self.request, "user", None)):
            return "Only the hot plate's owner or a superuser can control it."
        elif not hot_plate.remote_control:
            return "Remote control is off, so targets can only be set on the device."
        elif hot_plate.status != "Running":
            return "The hot plate isn't running."
        elif not hot_plate.is_online:
            return "The hot plate is offline. Its controls return once it reconnects."
        return None

    # -------------------------------------------------------------------------
    # Actions
    # -------------------------------------------------------------------------

    # NOTE: each action checks `_get_unavailable_reason` and, if there is one,
    # stops early so that the re-rendered sidebar shows it. Targets are saved
    # with `update` (not `save`) so that `updated_at` is left alone, because it
    # is the device's heartbeat.

    def reset_inputs(self):
        """
        Called when the sidebar opens, so that the inputs start from the saved
        targets instead of what was last entered.
        """
        self.form_data = {}

    def set_temperature(self):
        """
        Sets the target temperature from the input, which also turns the
        heater on.
        """
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if self._get_unavailable_reason(hot_plate):
            return
        # blank inputs are parsed as None (and negative numbers as text)
        temperature = self.form_data.get("temperature_setpoint")
        if (
            not isinstance(temperature, (int, float))
            or not 0 <= temperature <= self.max_temperature
        ):
            self.action_error = (
                f"Enter a target temperature from 0 to {self.max_temperature} °C."
            )
            return
        StirringHotPlate.objects.filter(id=hot_plate.id).update(
            target_temperature=temperature
        )

    def heater_off(self):
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if self._get_unavailable_reason(hot_plate):
            return
        StirringHotPlate.objects.filter(id=hot_plate.id).update(target_temperature=None)

    def set_stir_speed(self):
        """
        Sets the stirrer speed from the slider and direction, which also
        starts the stirrer.
        """
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if self._get_unavailable_reason(hot_plate):
            return
        speed = self.form_data.get("stir_speed_setpoint")
        if not isinstance(speed, (int, float)) or not 0 < speed <= 100:
            self.action_error = "Pick a stir speed from 5 to 100%."
            return
        sign = -1 if self.form_data.get("stir_direction") == "reverse" else 1
        StirringHotPlate.objects.filter(id=hot_plate.id).update(
            target_stir_speed=sign * speed / 100
        )

    def stirrer_off(self):
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if self._get_unavailable_reason(hot_plate):
            return
        StirringHotPlate.objects.filter(id=hot_plate.id).update(target_stir_speed=0)

    def change_stir_direction(self):
        """
        Applies the direction to a running stirrer. When the stirrer is off,
        nothing is saved and the direction is used when it next starts.
        """
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if self._get_unavailable_reason(hot_plate) or not hot_plate.target_stir_speed:
            return
        sign = -1 if self.form_data.get("stir_direction") == "reverse" else 1
        StirringHotPlate.objects.filter(id=hot_plate.id).update(
            target_stir_speed=sign * abs(hot_plate.target_stir_speed)
        )


class StirringHotPlateComponent(TableComponent):
    table = StirringHotPlate

    display_name = "Stirring Hot Plates"
    description_short = (
        "Stirring hot plates run from a Raspberry Pi (or similar computer) "
        "with `simmate-lab hotplate start`, along with their wiring, current "
        "targets, and status."
    )

    template_names = {
        "entries": "lab_automation/stirring_hot_plate/table.html",
        "entry": "lab_automation/stirring_hot_plate/view.html",
    }

    tabtitle_label_col = "name"


class StirringHotPlateReadingComponent(TableComponent):
    table = StirringHotPlateReading

    display_name = "Stirring Hot Plate Readings"
    description_short = (
        "Temperature, stir speed, and heater readings recorded every few "
        "seconds while a stirring hot plate runs."
    )

    template_names = {
        "entries": "lab_automation/stirring_hot_plate_reading/table.html",
    }

    enabled_component_types = ["dashboard", "entries"]
