import math
from datetime import UTC, datetime, timedelta

import pandas
import plotly.graph_objects as go
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.http import JsonResponse
from django.utils import timezone


class LiveCharts:
    """
    Adds live time-series charts to a component, shown with the
    `{% htmx_live_chart "example_name" %}` template tag.

    Each chart starts on the most recent `live_chart_default_window` of data
    and has buttons to jump to other windows (1h, 1d, etc.). Users can drag to
    scroll back in time, or switch to zoom (with the buttons beside the
    windows) to draw a box to zoom in on. Double-clicking shows all of the
    data. Whatever comes into view is loaded from the server, and ranges with
    lots of data are averaged so that the browser never gets more than
    `live_chart_max_points` at once.

    Charts are never redrawn when the component re-renders (e.g. with a
    `refresh_interval`). Instead, htmx keeps the chart as is and only new
    points are sent, so the user's zoom is kept. While the chart shows the
    latest data, it also slides along as new points come in.

    Subclasses set `live_charts` and define `get_live_chart_queryset` and
    `get_live_chart_figure`:

    ``` python
    class ExampleComponent(LiveCharts, HtmxComponent):
        live_charts = {"temperature": ["target_temperature", "temperature"]}

        def get_live_chart_queryset(self, name: str) -> QuerySet:
            return Reading.objects.filter(device_id=self.device_id)

        def get_live_chart_figure(self, name: str) -> go.Figure:
            figure = go.Figure()
            figure.add_scatter(mode="lines", line=dict(dash="dot"))  # target
            figure.add_scatter(mode="lines")  # temperature
            return figure
    ```

    Traces can shade the area under their line with `fill="tozeroy"`. The
    area then breaks at the line's gaps too (see `live_chart_max_gap`).

    Times are passed around as milliseconds since the epoch, which is how
    javascript counts time. Plotly shows these in the browser's timezone.
    """

    live_charts: dict[str, list[str]] = {}
    """
    The charts to show, mapping each chart's name to the columns that it plots.
    Each column gets one trace, in the same order as the figure's traces.
    """

    live_chart_time_column: str = "timestamp"
    """
    The column with the time of each row (the x-axis).
    """

    live_chart_windows: dict[str, timedelta | None] = {
        "1h": timedelta(hours=1),
        "1d": timedelta(days=1),
        "1w": timedelta(weeks=1),
        "1mo": timedelta(days=30),
        "All": None,
    }
    """
    The buttons shown above each chart. Each one shows the chart's latest
    window of time, where None shows all of the data.
    """

    live_chart_default_window: str = "1h"
    """
    Which of the `live_chart_windows` each chart starts on.
    """

    live_chart_max_points: int = 2000
    """
    Ranges with more rows than this are averaged into evenly spaced points.
    """

    live_chart_max_gap: timedelta | None = None
    """
    Points further apart than this get a break in their line (e.g. while a
    device was off), instead of a straight line across the gap. None always
    connects them.
    """

    live_charts_newest: dict[str, int | None] = {}
    """
    The time of each chart's newest point, as posted by the browser with the
    current request (see `post_parse`). Charts that aren't on the page yet
    are left out.
    """

    def get_live_chart_id(self, name: str) -> str:
        """
        Gives the html id of the chart, which is also the name of its hidden
        input (see "htmx/live_chart.html").
        """
        return f"{self.component_id}-{name}-chart"

    # -------------------------------------------------------------------------
    # Set by subclasses
    # -------------------------------------------------------------------------

    def get_live_chart_queryset(self, name: str) -> QuerySet:
        """
        Gives the rows to plot for the chart, which are filtered by time and
        averaged by `get_live_chart_data`.
        """
        raise NotImplementedError("Add `get_live_chart_queryset` to your component")

    def get_live_chart_figure(self, name: str) -> go.Figure:
        """
        Gives the styled figure for the chart, with one empty trace for each of
        its columns. The data, date axis, and drag behavior are added for you.
        """
        raise NotImplementedError("Add `get_live_chart_figure` to your component")

    # -------------------------------------------------------------------------
    # Data
    # -------------------------------------------------------------------------

    def get_live_chart_data(
        self,
        name: str,
        start: int = None,
        end: int = None,
    ) -> tuple[list[int], list[list[float | None]], bool]:
        """
        Loads a chart's data within a time range. When there are more than
        `live_chart_max_points` rows, they are averaged into time buckets. Each
        bucket is plotted at the time of its newest row, so the latest point
        is always a real reading.

        Override this to plot data that isn't in the database.

        Args:
            name: The name of the chart.
            start: The earliest time to include (in ms since the epoch), or
                None for no limit.
            end: The latest time to include (in ms since the epoch), or None
                for no limit.

        Returns:
            The time of each point (in ms since the epoch), a list of values
            for each of the chart's columns, and whether the points were
            averaged.
        """
        columns = self.live_charts[name]
        time_column = self.live_chart_time_column

        queryset = self.get_live_chart_queryset(name)
        if start is not None:
            start_time = datetime.fromtimestamp(start / 1000, UTC)
            queryset = queryset.filter(**{f"{time_column}__gte": start_time})
        if end is not None:
            end_time = datetime.fromtimestamp(end / 1000, UTC)
            queryset = queryset.filter(**{f"{time_column}__lte": end_time})
        rows = queryset.order_by(time_column).values_list(time_column, *columns)

        df = pandas.DataFrame.from_records(rows, columns=["time", *columns])
        if df.empty:
            return [], [[] for _ in columns], False
        df["time"] = (df["time"] - pandas.Timestamp(0, tz="UTC")) // pandas.Timedelta(
            milliseconds=1
        )
        # columns with only empty values (e.g. the heater was off) aren't
        # numeric otherwise
        df[columns] = df[columns].astype(float)

        averaged = len(df) > self.live_chart_max_points
        if averaged:
            # Buckets are a power of two seconds wide and line up with the
            # epoch, so panning at the same zoom level gives the same buckets
            span = df["time"].iloc[-1] - df["time"].iloc[0]
            seconds = max(span / 1000 / self.live_chart_max_points, 1)
            width = 1000 * 2 ** math.ceil(math.log2(seconds))
            df = df.groupby(df["time"] // width).agg(
                {"time": "max", **{column: "mean" for column in columns}}
            )

        if self.live_chart_max_gap:
            # Rows of empty values break the line at each gap: one just after
            # the point before it, and one just before the point after it.
            # Filled areas drop to zero at both (see `get_context`), so they
            # break there too. Averaged points can be up to two buckets apart
            # without there being a gap.
            max_gap = self.live_chart_max_gap.total_seconds() * 1000
            if averaged:
                max_gap = max(max_gap, 2 * width)
            time = df["time"]
            is_gap = time.diff() > max_gap
            if is_gap.any():
                gap_starts = time.shift(fill_value=0)[is_gap] + 1
                gap_ends = time[is_gap] - 1
                breaks = pandas.DataFrame(
                    {"time": pandas.concat([gap_starts, gap_ends])}
                )
                df = pandas.concat([df, breaks], ignore_index=True).sort_values("time")

        x = df["time"].tolist()
        # NaN isn't valid JSON, so gaps are sent as None
        ys = [
            df[column].astype(object).where(df[column].notna(), None).tolist()
            for column in columns
        ]
        return x, ys, averaged

    # -------------------------------------------------------------------------
    # Rendering
    # -------------------------------------------------------------------------

    def post_parse(self):
        """
        Takes the time of each chart's newest point out of the posted data
        (from the hidden input in "htmx/live_chart.html"), so that it doesn't
        end up in `form_data`.
        """
        super().post_parse()
        self.live_charts_newest = {}
        for name in self.live_charts:
            chart_id = self.get_live_chart_id(name)
            if chart_id in self.post_data:
                self.live_charts_newest[name] = self.post_data.pop(chart_id)

    def get_context(self) -> dict:
        """
        Adds `live_charts` to the context, which `{% htmx_live_chart %}` reads.

        The first time a chart is rendered, it gets its full figure. After
        that, the browser keeps its chart, so only the newer points are sent.
        """
        context = super().get_context()
        context["live_charts"] = {}
        now = int(timezone.now().timestamp() * 1000)
        # the window buttons in ms (None shows all of the data)
        windows = {
            label: int(window.total_seconds() * 1000) if window else None
            for label, window in self.live_chart_windows.items()
        }

        for name in self.live_charts:
            chart_id = self.get_live_chart_id(name)

            # The browser already has this chart, so we only send the points
            # after its newest one. This is None while it shows an older
            # range, which shouldn't get the new points.
            if name in self.live_charts_newest:
                newest = self.live_charts_newest[name]
                if newest is not None:
                    # The newest point is loaded again so that a gap right
                    # after it gets its break (see `live_chart_max_gap`).
                    # The browser skips the points it already has.
                    x, ys, _ = self.get_live_chart_data(name, start=newest)
                    if x and x[-1] > newest:
                        self.js_actions.append({"extendLiveChart": [chart_id, x, ys]})
                context["live_charts"][name] = {"id": chart_id}
                continue

            # Otherwise, this is the chart's first render (or it wasn't on the
            # page before), so we send the full figure
            window = windows[self.live_chart_default_window]
            start = now - window if window else None
            x, ys, averaged = self.get_live_chart_data(name, start=start)

            figure = self.get_live_chart_figure(name)
            # Plotly fills straight across the gaps in a line, so each filled
            # area is drawn by its own trace instead. These go behind the
            # traces of the columns and drop to zero at gaps (and empty
            # values). The browser does the same for later data (see
            # `getLiveChartSeries` in "live_charts.js").
            fills = [
                i for i, trace in enumerate(figure.data) if trace.fill == "tozeroy"
            ]
            areas = []
            for i in fills:
                area = go.Scatter(figure.data[i])
                area.update(line_width=0, hoverinfo="skip")
                areas.append(area)
                figure.data[i].fill = None
            figure = go.Figure(data=[*areas, *figure.data], layout=figure.layout)
            series = [[0 if y is None else y for y in ys[i]] for i in fills] + ys
            for trace, y in zip(figure.data, series):
                trace.update(x=x, y=y)
            # the view ends at the newest point (or now), so that it follows
            # new points even when the device's clock is a little ahead
            end = max(now, x[-1]) if x else now
            # Dragging starts out scrolling through time, with the y-axis
            # locked so that it always fits. The buttons above the chart
            # switch to zooming (see `setLiveChartDragmode`).
            dragmode = "pan"
            figure.update_layout(
                dragmode=dragmode,
                xaxis=dict(type="date", range=[start, end] if window else None),
                yaxis=dict(fixedrange=True),
            )

            context["live_charts"][name] = {
                "id": chart_id,
                "figure": figure,
                "dragmode": dragmode,
                "fills": fills,
                "windows": windows,
                "loaded_start": start,
                "averaged": averaged,
            }

        return context

    # -------------------------------------------------------------------------
    # Actions
    # -------------------------------------------------------------------------

    def load_live_chart(
        self,
        chart: str,
        start: int = None,
        end: int = None,
    ) -> JsonResponse:
        """
        Sends the browser a chart's data within a time range, for when the
        user moves to a part of the chart that isn't loaded yet. This is
        called by "live_charts.js".

        Args:
            chart: The name of the chart.
            start: The earliest time to send (in ms since the epoch), or None
                for no limit.
            end: The latest time to send (in ms since the epoch), or None for
                no limit (which keeps the chart live).
        """
        if chart not in self.live_charts:
            raise PermissionDenied(f"Unknown chart: {chart}")
        x, ys, averaged = self.get_live_chart_data(chart, start=start, end=end)
        chart_id = self.get_live_chart_id(chart)
        return JsonResponse(
            [{"setLiveChartData": [chart_id, start, end, x, ys, averaged]}],
            safe=False,
        )
