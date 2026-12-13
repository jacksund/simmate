from datetime import timedelta

import plotly.graph_objects as go
from django.db.models import F, QuerySet
from django.utils import timezone

from simmate.apps.inventory_management.components.location import LocationInput
from simmate.website.data_explorer.components import TableComponent
from simmate.website.htmx.components import HtmxComponent, LiveCharts

from ..models import StirringHotPlate, StirringHotPlateReading
from .sensors import get_sensor_figure


class StirringHotPlateCardComponent(LiveCharts, HtmxComponent):
    """
    A live card for a single stirring hot plate, showing its status, targets,
    and charts of its temperature & stir speed. The charts start on the last
    hour, and older readings load as the user scrolls back (see `LiveCharts`).

    While it is running, the hot plate's owner (or a superuser) also gets a
    button that opens its controls in a sidebar
    (`StirringHotPlateControlsComponent`). Use the
    "lab_automation/stirring_hot_plate/card.html" template to show both.
    """

    template_name = "lab_automation/components/stirring_hot_plate_card.html"

    refresh_interval: str = "5s"

    hot_plate_id: int = None
    """
    The id of the `StirringHotPlate` to show. Set in the template tag, e.g.
    `{% htmx_component "stirring-hot-plate-card-component" hot_plate_id=1 %}`
    """

    chart_height: int = 180
    """
    The height of each chart in pixels.
    """

    live_charts = {
        "temperature": ["temperature", "target_temperature"],
        "stir_speed": ["stir_speed_percent"],
    }

    # Readings are taken every few seconds (and saved up while the server is
    # down), so longer gaps mean the hot plate was off
    live_chart_max_gap = timedelta(minutes=1)

    def get_live_chart_queryset(self, name: str) -> QuerySet:
        # stir speeds are stored from -1 to 1, but shown as percentages
        return StirringHotPlateReading.objects.filter(
            hot_plate_id=self.hot_plate_id
        ).annotate(stir_speed_percent=F("stir_speed") * 100)

    def get_live_chart_figure(self, name: str) -> go.Figure:
        if name == "temperature":
            figure = get_sensor_figure(
                color="#dc3545", units="°C", fill=True, height=self.chart_height
            )
            # The target is from each reading (instead of the hot plate's
            # current one), so that past targets show when scrolling back.
            # It has gaps while the heater was off.
            figure.add_scatter(
                mode="lines",
                line=dict(color="rgba(128,128,128,0.6)", width=1, dash="dot"),
                line_shape="hv",
                hovertemplate="Set %{y:.1f} °C<extra></extra>",
            )
            return figure
        # The readings are the speed that the stirrer was set to, so there
        # is no separate target line. Each speed holds until it is changed,
        # so the line is stepped. The axis grows to -100% for reverse.
        figure = get_sensor_figure(
            color="#6f42c1",
            units="%",
            decimals=0,
            value_range=(0, 100),
            fill=True,
            height=self.chart_height,
        )
        figure.update_traces(line_shape="hv")
        return figure

    def get_context(self):
        ctx = super().get_context()

        hot_plate = StirringHotPlate.objects.select_related("owner", "location").get(
            id=self.hot_plate_id
        )
        # the current values are from the newest reading in the last hour
        latest = (
            hot_plate.readings.filter(
                timestamp__gte=timezone.now() - timedelta(hours=1)
            )
            .order_by("-timestamp")
            .first()
        )
        target_stir_speed = hot_plate.target_stir_speed * 100

        # The device reports the targets it is using in each reading, so a
        # mismatch means it hasn't picked up a change made here yet
        if latest:
            temperature_syncing = (
                latest.target_temperature != hot_plate.target_temperature
            )
            stir_syncing = (
                latest.stir_speed,
                latest.stir_on_time,
                latest.stir_off_time,
                latest.stir_alternate,
            ) != (
                hot_plate.target_stir_speed,
                hot_plate.stir_on_time,
                hot_plate.stir_off_time,
                hot_plate.stir_alternate,
            )
        else:
            temperature_syncing = stir_syncing = False

        is_operator = hot_plate.is_operator(getattr(self.request, "user", None))

        ctx.update(
            hot_plate=hot_plate,
            current_temperature=latest.temperature if latest else None,
            current_stir_speed=(
                latest.stir_speed * 100
                if latest and latest.stir_speed is not None
                else None
            ),
            target_stir_speed=target_stir_speed,
            temperature_syncing=temperature_syncing,
            stir_syncing=stir_syncing,
            # the sidebar explains when the targets can't be changed (e.g.
            # remote control is off), where powering off is still allowed
            can_control=is_operator and hot_plate.status == "Running",
        )
        return ctx


class StirringHotPlateOverviewComponent(StirringHotPlateCardComponent):
    """
    The same live view as the card, but laid out for the hot plate's own page
    (with larger charts).
    """

    template_name = "lab_automation/components/stirring_hot_plate_overview.html"

    chart_height = 300


class StirringHotPlateControlsComponent(HtmxComponent):
    """
    The controls of a stirring hot plate, laid out like its front panel: a
    heater switch & target temperature, a stirrer switch, speed, direction,
    and stir cycle (with quick presets), and a button to power it off. Shown in
    a sidebar that is opened from the hot plate's card or page (see
    "lab_automation/stirring_hot_plate/for_view/controls_sidebar.html").

    The heater turns on from its switch or by setting a temperature. The
    stirrer only turns on from its switch, so while it is off, its other
    inputs are just what it will start with.

    Only the hot plate's owner (or a superuser) can use the controls, and only
    while it is online with remote control on. Powering off works either way.
    Changes are picked up by the device at its next sync.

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

    stir_cycle_presets: list[dict] = [
        dict(label="Pulse", on_time=5, off_time=55, alternate=False),
        dict(label="Pulse & alternate", on_time=5, off_time=55, alternate=True),
        dict(label="Reverse every 30 s", on_time=30, off_time=0, alternate=True),
    ]
    """
    The quick buttons for common stir cycles, each with a `label`, `on_time` and
    `off_time` (in seconds), and `alternate`. They set the cycle only, because
    the right speed depends on the stir bar and vessel.
    """

    def get_context(self):
        ctx = super().get_context()
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        target_stir_speed = hot_plate.target_stir_speed * 100
        # the cycle inputs start from the saved cycle, or else 5 s every minute
        has_cycle = hot_plate.stir_on_time is not None
        ctx.update(
            hot_plate=hot_plate,
            target_stir_speed=abs(target_stir_speed),
            has_stir_cycle=has_cycle,
            unavailable_reason=self._get_unavailable_reason(hot_plate),
            can_power_off=(
                hot_plate.is_operator(getattr(self.request, "user", None))
                and hot_plate.status == "Running"
                and not hot_plate.shutdown_flag
            ),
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
            stir_pattern=self.form_data.get(
                "stir_pattern", "cycle" if has_cycle else "continuous"
            ),
            stir_on_time_setpoint=self.form_data.get(
                "stir_on_time_setpoint", hot_plate.stir_on_time if has_cycle else 5
            ),
            stir_off_time_setpoint=self.form_data.get(
                "stir_off_time_setpoint", hot_plate.stir_off_time if has_cycle else 55
            ),
            stir_alternate=self.form_data.get(
                "stir_alternate", hot_plate.stir_alternate
            ),
        )
        return ctx

    def post_parse(self):
        # An unchecked switch isn't posted, so without this, the alternate
        # switch would stay on in `form_data` after it is turned off
        self.post_data.setdefault("stir_alternate", False)

    def _get_unavailable_reason(self, hot_plate: StirringHotPlate) -> str | None:
        """
        Why the current user can't change the hot plate's targets right now
        (shown in place of the controls), or None if they can.
        """
        if not hot_plate.is_operator(getattr(self.request, "user", None)):
            return "Only the hot plate's owner or a superuser can control it."
        # checked before `shutdown_flag`, which stays on until the next start
        elif hot_plate.status != "Running":
            return "The hot plate isn't running."
        elif hot_plate.shutdown_flag:
            return (
                "Power off requested. The heater and stirrer turn off at the "
                "hot plate's next sync."
            )
        elif not hot_plate.remote_control:
            return "Remote control is off, so targets can only be set on the device."
        elif not hot_plate.is_online:
            return "The hot plate is offline. Its controls return once it reconnects."
        return None

    # -------------------------------------------------------------------------
    # Actions
    # -------------------------------------------------------------------------

    # NOTE: each action (except `power_off`) checks `_get_unavailable_reason`
    # and, if there is one, stops early so that the re-rendered sidebar shows
    # it. Changes are saved with `update` (not `save`) so that `updated_at` is
    # left alone, because it is the device's heartbeat.

    def reset_inputs(self):
        """
        Called when the sidebar opens, so that the inputs start from the saved
        targets instead of what was last entered.
        """
        self.form_data = {}

    def power_off(self):
        """
        Asks the hot plate to shut down at its next sync. Unlike the other
        controls, this works even when remote control is off.
        """
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if not hot_plate.is_operator(getattr(self.request, "user", None)):
            return  # the re-rendered sidebar says why
        StirringHotPlate.objects.filter(id=hot_plate.id).update(shutdown_flag=True)

    def heater_on(self):
        """
        Turns the heater on at the temperature in the input, or moves a heater
        that is already on to it. Used by the heater switch, the "Set" button,
        and pressing Enter in the input. This also clears the hot plate's
        error, if it has one.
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
            target_temperature=temperature,
            error=None,
            error_message=None,
        )

    def heater_off(self):
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if self._get_unavailable_reason(hot_plate):
            return
        StirringHotPlate.objects.filter(id=hot_plate.id).update(target_temperature=None)

    def stirrer_on(self):
        """
        Turns the stirrer on at the speed, direction, and stir cycle in the
        inputs, or moves a stirrer that is already on to them.
        """
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if self._get_unavailable_reason(hot_plate):
            return
        speed = self.form_data.get("stir_speed_setpoint")
        if not isinstance(speed, (int, float)) or not 0 < speed <= 100:
            self.action_error = "Pick a stir speed from 5 to 100%."
            return
        sign = -1 if self.form_data.get("stir_direction") == "reverse" else 1

        if self.form_data.get("stir_pattern") == "cycle":
            on_time = self.form_data.get("stir_on_time_setpoint")
            off_time = self.form_data.get("stir_off_time_setpoint")
            # blank inputs are parsed as None (and negative numbers as text)
            if (
                not isinstance(on_time, (int, float))
                or not isinstance(off_time, (int, float))
                or on_time < 1
                or off_time < 0
            ):
                self.action_error = (
                    "Enter a stir time of at least 1 s and a pause of 0 s or more."
                )
                return
            alternate = bool(self.form_data.get("stir_alternate"))
        else:
            on_time, off_time, alternate = None, 0, False

        StirringHotPlate.objects.filter(id=hot_plate.id).update(
            target_stir_speed=sign * speed / 100,
            stir_on_time=on_time,
            stir_off_time=off_time,
            stir_alternate=alternate,
        )

    def stirrer_off(self):
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if self._get_unavailable_reason(hot_plate):
            return
        StirringHotPlate.objects.filter(id=hot_plate.id).update(target_stir_speed=0)

    def update_stirrer(self):
        """
        Applies the stirrer inputs (speed, direction, and stir cycle) to a
        running stirrer. Used by every stirrer input except its switch. When
        the stirrer is off, nothing is saved and the inputs are used when it
        next starts.
        """
        hot_plate = StirringHotPlate.objects.get(id=self.hot_plate_id)
        if hot_plate.target_stir_speed:
            self.stirrer_on()

    def set_stir_cycle_preset(self):
        """
        Fills the stir cycle inputs from one of the `stir_cycle_presets` (its
        index is posted as "preset") and applies them to a running stirrer.
        """
        preset = self.stir_cycle_presets[int(self.post_data.get("preset"))]
        self.form_data.update(
            stir_pattern="cycle",
            stir_on_time_setpoint=preset["on_time"],
            stir_off_time_setpoint=preset["off_time"],
            stir_alternate=preset["alternate"],
        )
        self.update_stirrer()


class StirringHotPlateComponent(TableComponent, LocationInput):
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
        "update": "lab_automation/stirring_hot_plate/form.html",
    }

    enabled_component_types = ["dashboard", "entries", "entry", "update"]

    tabtitle_label_col = "name"

    @classmethod
    def has_permission(cls, user, component_type, table_entry=None) -> bool:
        # anyone can view, but only staff can edit (as with running devices)
        if component_type != "update":
            return True
        return bool(
            user and user.is_authenticated and (user.is_staff or user.is_superuser)
        )

    # -------------------------------------------------------------------------

    # ENTRY VIEW

    @classmethod
    def get_extra_entry_context(cls, request, table_entry: StirringHotPlate) -> dict:
        location = table_entry.location
        return {"location_path": location.get_path() if location else []}

    # -------------------------------------------------------------------------

    # UPDATE

    # Only the location is edited here. Everything else is reported by the
    # device or set with its controls (see `StirringHotPlateControlsComponent`).

    post_data_mappings = LocationInput.location_post_data_mappings

    mount_for_update_columns = ["location_id"]

    def save_to_db_for_update(self):
        # A full save would also write back every other column as it was when
        # the form was opened (e.g. undoing a newer target temperature), and it
        # would change `updated_at`, which is the device's heartbeat.
        self.table_entry.update_wo_timestamp(location_id=self.form_data["location_id"])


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
