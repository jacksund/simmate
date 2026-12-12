Displays a live time-series chart (such as readings from a lab device) that keeps updating without being redrawn, so users can zoom and scroll back through its full history while new points come in.

Charts come from the `LiveCharts` mixin, which loads the data and keeps each chart up to date. The template tag only says where each chart goes.

## Basic use

=== "frontend (html+django)"

    ``` html+django
    {% extends "htmx/form_base.html" %}

    {% block form %}
        {% htmx_live_chart "temperature" %}
    {% endblock %}
    ```

=== "backend (python)"

    ``` python
    import plotly.graph_objects as go
    from django.db.models import QuerySet

    from simmate.website.htmx.components import HtmxComponent, LiveCharts

    from .models import Reading


    class DeviceComponent(LiveCharts, HtmxComponent):

        template_name = "my_app/device.html"

        # new points are sent every time the component refreshes
        refresh_interval = "5s"

        device_id: int = None

        # each chart's name and the columns it plots (one trace per column)
        live_charts = {"temperature": ["temperature", "target_temperature"]}

        def get_live_chart_queryset(self, name: str) -> QuerySet:
            # the rows to plot, which are filtered by their `timestamp` column
            return Reading.objects.filter(device_id=self.device_id)

        def get_live_chart_figure(self, name: str) -> go.Figure:
            # a styled figure with one empty trace per column
            figure = go.Figure()
            figure.add_scatter(mode="lines", line=dict(color="#dc3545"))
            figure.add_scatter(mode="lines", line=dict(dash="dot"))
            return figure
    ```

The component's own context (from `get_context`) comes through as usual, so the chart can sit alongside other live values like the latest reading.

## Parameters

| Parameter | Description |
| --------- | ----------- |
| `name` | The name of the chart, which must be a key in the component's `live_charts`.<br><small>*Type: `str`, Default: —*</small> |
| `buttons` | Whether to show the drag mode and time window buttons above the chart. Set this to `False` to place them elsewhere (see below).<br><small>*Type: `bool`, Default: `True`*</small> |

## Placing the buttons elsewhere

The buttons go in a row above the chart by default. To save space, you can put them somewhere else instead, such as beside the latest reading, with `htmx_live_chart_buttons`:

``` html+django
<div class="d-flex align-items-center">
    <span class="fs-2">{{ current_temperature }} °C</span>
    <div class="ms-auto">{% htmx_live_chart_buttons "temperature" %}</div>
</div>
{% htmx_live_chart "temperature" buttons=False %}
```

Like the chart, htmx keeps the buttons as they are when the component re-renders.

## Mixin options

These are class attributes of `LiveCharts`, which you can override on your component:

| Attribute | Description |
| --------- | ----------- |
| `live_charts` | Maps each chart's name to the columns that it plots. Each column gets one trace, in the same order as the figure's traces.<br><small>*Type: `dict[str, list[str]]`, Default: `{}`*</small> |
| `live_chart_time_column` | The column with the time of each row (the x-axis).<br><small>*Type: `str`, Default: `"timestamp"`*</small> |
| `live_chart_windows` | The buttons shown above each chart, mapping each label to how far back it shows (`None` shows all of the data).<br><small>*Type: `dict[str, timedelta \| None]`, Default: 1h, 1d, 1w, 1mo, and All*</small> |
| `live_chart_default_window` | Which of the `live_chart_windows` each chart starts on.<br><small>*Type: `str`, Default: `"1h"`*</small> |
| `live_chart_max_points` | Ranges with more rows than this are averaged into evenly spaced points.<br><small>*Type: `int`, Default: `2000`*</small> |
| `live_chart_max_gap` | Points further apart than this get a break in their line (e.g. while a device was off), instead of a straight line across the gap. `None` always connects them.<br><small>*Type: `timedelta \| None`, Default: `None`*</small> |

To plot data that isn't in the database, override `get_live_chart_data` instead of `get_live_chart_queryset`.

## How it works

- **Using the chart:** the window buttons jump to the latest hour, day, etc. Dragging scrolls back in time by default, with the y-axis always fitting the data. The pan & zoom buttons beside them switch dragging to drawing a box to zoom in on (on both axes). Double-click to see all of the data.
- **Loading history:** whenever a range comes into view that isn't loaded yet, the browser asks the component for it (via `load_live_chart`). Long ranges are averaged down to `live_chart_max_points`, and zooming in on averaged data loads it in full detail.
- **No redraws:** each chart is wrapped in an `hx-preserve` element, so htmx keeps the chart as is when the component re-renders. Only the first render sends the full figure.
- **New points:** each chart has a hidden input with the time of its newest point, which is posted whenever the component refreshes. The component then sends just the newer points, which are added to the chart with `Plotly.extendTraces`. While the chart shows the latest data, its view slides along with them. If the user has scrolled back in time, the view stays where it is.
- **Filled areas:** a trace with `fill="tozeroy"` gets its area drawn by its own trace behind the lines, which drops to zero at gaps. Plotly would otherwise fill straight across the gaps in the line.
- **Times:** the x-axis shows times in the browser's timezone.

The browser side lives in `simmate/website/htmx/static/js/live_charts.js`.
