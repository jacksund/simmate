import random
from datetime import datetime

import plotly.graph_objects as go

from simmate.website.htmx.components.base import HtmxComponent
from simmate.website.htmx.components.utils import style_dashboard_figure


def get_sensor_figure(
    color: str,
    units: str,
    x: list[datetime] = None,
    y: list[float] = None,
    decimals: int = 1,
    target: float = None,
    value_range: tuple[float, float] = None,
    fill: bool = False,
    height: int = 160,
) -> go.Figure:
    """
    Builds the small history chart shown on sensor cards, with an optional
    dotted line at the `target` value.

    Args:
        color: The hex color of the line (e.g. "#dc3545").
        units: The units shown when hovering over a reading.
        x: The time of each reading. Leave empty for live charts, which get
            their data from the `LiveCharts` mixin.
        y: The value of each reading.
        decimals: The number of decimals shown when hovering over a reading.
        target: The value to draw a dotted line at, if any.
        value_range: The range that the y-axis always includes, which grows
            to fit any readings outside of it.
        fill: Whether to shade the area under the line. The y-axis then
            always includes zero.
        height: The height of the chart in pixels.

    Returns:
        The plotly figure.
    """
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    figure = go.Figure(
        go.Scatter(
            x=x,
            y=y,
            mode="lines",
            line=dict(color=color, width=2),
            fill="tozeroy" if fill else None,
            fillcolor=f"rgba({r},{g},{b},0.08)",
            hovertemplate=f"%{{y:.{decimals}f}} {units}<extra></extra>",
        )
    )
    if target is not None:
        figure.add_hline(
            y=target,
            line=dict(color="rgba(128,128,128,0.6)", width=1, dash="dot"),
        )
    style_dashboard_figure(figure)
    figure.update_layout(
        height=height,
        margin=dict(t=5, r=5, l=40, b=25),
        font=dict(size=11),
        showlegend=False,
        xaxis=dict(showgrid=False),
        yaxis=dict(autorangeoptions=dict(include=value_range)),
    )
    return figure


class SimulatedSensorComponent(HtmxComponent):
    """
    A card showing the live reading of a (simulated) sensor along with a
    small history chart. Readings drift from `start` towards `target` with
    some gaussian noise.

    Each subclass automatically gets its own `history_x` and `history_y` lists
    so that every sensor keeps a separate history.
    """

    template_name: str = "lab_automation/components/sensor_card.html"

    refresh_interval: str = "2s"

    label: str = None
    units: str = None
    icon: str = "bi-activity"
    color: str = "#0d6efd"
    decimals: int = 1

    start: float = None
    target: float = None
    rate: float = 0.1
    """
    Fraction of the remaining distance to `target` covered on each reading.
    """
    noise: float = 0.5
    value_range: tuple[float, float] = None
    """
    Readings are clipped to this range, which the chart's y-axis also always
    includes.
    """
    nominal_range: tuple[float, float] = None
    """
    Readings outside of this range are labeled as "out of range".
    """
    fill: bool = False
    """
    Whether to shade the area under the chart's line.
    """

    history_x: list[datetime] = None
    history_y: list[float] = None
    max_points: int = 1000

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls.history_x = []
        cls.history_y = []

    # -------------------------------------------------------------------------
    # Rendering
    # -------------------------------------------------------------------------

    def get_context(self):
        ctx = super().get_context()
        x, y = self.get_latest_data()
        current_value = y[-1]

        status_text, status_theme = self.get_status(current_value)
        ctx.update(
            current_value=f"{current_value:.{self.decimals}f}",
            status_text=status_text,
            status_theme=status_theme,
            figure=self.get_figure(x, y),
        )
        return ctx

    def get_status(self, value: float) -> tuple[str, str]:
        """
        Labels a reading as nominal, ramping (still on its way from `start` to
        `target`), or out of range. Returns the label and its bootstrap color.
        """
        if not self.nominal_range:
            return "nominal", "success"
        low, high = self.nominal_range
        if low <= value <= high:
            return "nominal", "success"
        if min(self.start, self.target) <= value <= max(self.start, self.target):
            return "ramping", "info"
        return "out of range", "warning"

    def get_figure(self, x: list[datetime], y: list[float]) -> go.Figure:
        return get_sensor_figure(
            x=x,
            y=y,
            color=self.color,
            units=self.units,
            decimals=self.decimals,
            target=self.target,
            value_range=self.value_range,
            fill=self.fill,
        )

    # -------------------------------------------------------------------------
    # Data
    # -------------------------------------------------------------------------

    @classmethod
    def get_latest_data(cls) -> tuple[list[datetime], list[float]]:
        """
        Simulates a new sensor reading and returns the full history.
        """
        cls.history_x.append(datetime.now())
        if not cls.history_y:
            cls.history_y.append(cls.start)
        else:
            current = cls.history_y[-1]
            new_y = (
                current + (cls.target - current) * cls.rate + random.gauss(0, cls.noise)
            )
            if cls.value_range:
                new_y = max(cls.value_range[0], min(cls.value_range[1], new_y))
            cls.history_y.append(new_y)

        if len(cls.history_x) > cls.max_points:
            del cls.history_x[: -cls.max_points]
            del cls.history_y[: -cls.max_points]

        return cls.history_x, cls.history_y


# -----------------------------------------------------------------------------
# Lab environment
# -----------------------------------------------------------------------------


class AmbientTempComponent(SimulatedSensorComponent):
    label = "Ambient Temp"
    units = "°C"
    icon = "bi-thermometer-half"
    color = "#009485"
    start = 22.4
    target = 22.4
    noise = 0.2
    nominal_range = (18, 26)


class HumidityComponent(SimulatedSensorComponent):
    label = "Humidity"
    units = "%"
    icon = "bi-droplet"
    color = "#0dcaf0"
    start = 35.0
    target = 35.0
    noise = 0.5
    value_range = (0, 100)
    fill = True
    nominal_range = (30, 50)


class AirQualityComponent(SimulatedSensorComponent):
    label = "Air Quality (VOC)"
    units = "ppb"
    icon = "bi-wind"
    color = "#0d6efd"
    decimals = 0
    start = 42.0
    target = 42.0
    noise = 1.0
    nominal_range = (0, 220)
