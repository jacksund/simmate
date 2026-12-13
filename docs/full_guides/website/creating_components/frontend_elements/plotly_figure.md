Displays a Plotly figure as an interactive HTML element.

We use [Plotly](https://plotly.com/python/) under the hood to generate graphs. This component safely converts a python `Figure` to HTML.

## Basic use

=== "frontend (html+django)"

    ``` html+django
    {% htmx_plotly_figure component.figure %}
    ```

=== "backend (python)"

    ``` python
    import plotly.graph_objects as go
    from simmate.website.htmx.components.base import HtmxComponent

    class ExamplePlotComponent(HtmxComponent):

        @property
        def figure(self):
            # Generate the figure to display
            fig = go.Figure(data=go.Scatter(x=[1, 2, 3], y=[10, 15, 13]))
            return fig
    ```

## Parameters

| Parameter | Description |
| --------- | ----------- |
| `figure` | The `plotly.graph_objects.Figure` object to render.<br><small>*Type: `Figure`, Default: —*</small> |
| `div_id` | The ID for the figure's HTML div. If left as `None`, a random ID is used so that Plotly rebuilds the figure whenever htmx swaps it in.<br><small>*Type: `str`, Default: `None`*</small> |
| `show_modebar` | Whether to show Plotly's toolbar (zoom, pan, download, etc.) when hovering over the figure.<br><small>*Type: `bool`, Default: `True`*</small> |

## Dynamic Updates

For figures that change over time, set a `refresh_interval` on the component so that it re-renders itself (and its figure) on that interval. This redraws the whole figure each time, which is simple but resets the user's zoom.

=== "frontend (html+django)"

    ``` html+django
    {% extends "htmx/form_base.html" %}

    {% block form %}
        {% htmx_plotly_figure component.figure %}
    {% endblock %}
    ```

=== "backend (python)"

    ``` python
    import plotly.graph_objects as go
    from simmate.website.htmx.components.base import HtmxComponent

    class TemperaturePlotComponent(HtmxComponent):

        template_name: str = "my_app/components/temperature_plot.html"

        refresh_interval = "5s"

        @property
        def figure(self):
            # Generate the latest figure. This is called on every refresh.
            fig = go.Figure(data=go.Scatter(x=[1, 2, 3], y=[10, 15, 13]))
            return fig
    ```

!!! tip
    For data that keeps coming in over time (like readings from lab equipment), use a [live chart](live_chart.md) instead. These are never redrawn: new points are added to the existing chart, and users can scroll back through the full history.
