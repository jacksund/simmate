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
            .values_list("timestamp", "temperature", "stir_speed")
        )
        times = [timestamp for timestamp, _, _ in readings]
        temperatures = [temperature for _, temperature, _ in readings]
        # stir speeds are stored from -1 to 1, but shown as percentages
        stir_speeds = [
            stir_speed * 100 if stir_speed is not None else None
            for _, _, stir_speed in readings
        ]
        target_stir_speed = hot_plate.target_stir_speed * 100

        ctx.update(
            hot_plate=hot_plate,
            current_temperature=temperatures[-1] if readings else None,
            current_stir_speed=stir_speeds[-1] if readings else None,
            target_stir_speed=target_stir_speed,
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
