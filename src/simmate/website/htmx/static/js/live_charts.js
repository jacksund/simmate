// Live time-series charts, shown with the `htmx_live_chart` template tag and
// filled by the `LiveCharts` component mixin. Times are in ms since the epoch.
//
// Each chart only holds the data around what's in view. Whenever the view
// changes (window buttons, dragging, zooming, or double-clicking), we check
// that the data covers it and load the new range from the server if not.
//
// A chart is "live" while its data reaches the latest point. Its hidden input
// then holds the time of its newest point, which is posted with each refresh
// of the component so that the server only sends newer points. The input is
// blank while an older range is shown, which stops new points being added.

const LIVE_CHART_MAX_POINTS = 20000; // per trace, as new points pile up


function getLiveChart(chartId) {
    // the plotly div, which also holds the chart's state in `liveChart`
    return document.getElementById(chartId)?.querySelector(".plotly-graph-div");
}


function getLiveChartRange(plot) {
    // Plotly shows ms times in the browser's timezone, so it gives the x-axis
    // range as local date strings. `r2l` turns these into ms (as if they were
    // UTC), which we shift back by the timezone offset.
    const xaxis = plot._fullLayout.xaxis;
    return xaxis.range.map((value) => {
        const localMs = xaxis.r2l(value);
        return localMs + new Date(localMs).getTimezoneOffset() * 60000;
    });
}


function initLiveChart(chartId, loadUrl, loadedStart, averaged) {
    const plot = getLiveChart(chartId);
    const input = document.getElementById(chartId).querySelector("input");
    // when there's no data, any new point must come after the start
    input.value = plot.data[0].x.at(-1) ?? loadedStart ?? 0;
    plot.liveChart = {
        loadUrl: loadUrl,
        input: input,
        // the time range that the data covers (open-ended while live)
        loaded: [loadedStart ?? -Infinity, Infinity],
        averaged: averaged,
        pending: null, // the range being loaded
    };
    // wait until dragging or zooming stops before loading anything
    let timer;
    plot.on("plotly_relayout", () => {
        clearTimeout(timer);
        timer = setTimeout(() => loadLiveChartView(plot), 250);
    });
}


function loadLiveChartView(plot) {
    // Loads the range in view, unless the chart's data already covers it
    const chart = plot.liveChart;
    const [loadedStart, loadedEnd] = chart.loaded;
    let start = null;
    let end = null;

    if (plot._fullLayout.xaxis.autorange) {
        // showing everything (e.g. after a double-click)
        if (loadedStart === -Infinity && loadedEnd === Infinity) return;
    } else {
        const [viewStart, viewEnd] = getLiveChartRange(plot);
        const width = viewEnd - viewStart;
        const isCovered = viewStart >= loadedStart && viewEnd <= loadedEnd;
        // averaged data loses its detail as you zoom in
        const times = plot.data[0].x;
        const isDetailed =
            !chart.averaged || 2 * width >= times.at(-1) - times[0];
        if (isCovered && isDetailed) return;

        // a bit extra on each side, so that small drags don't need a load
        start = Math.round(viewStart - width / 2);
        end = Math.round(viewEnd + width / 2);
        if (end >= Date.now()) end = null; // keep the chart live
    }

    chart.pending = [start, end];
    const params = new URLSearchParams({
        start: JSON.stringify(start),
        end: JSON.stringify(end),
    });
    // the response runs `setLiveChartData` (see "htmx_utils.js")
    htmx.ajax("POST", `${chart.loadUrl}&${params}`, { source: plot, swap: "none" });
}


function setLiveChartWindow(chartId, windowMs) {
    // For the window buttons. The new view is then loaded by `loadLiveChartView`
    const plot = getLiveChart(chartId);
    if (windowMs === null) {
        Plotly.relayout(plot, { "xaxis.autorange": true });
        return;
    }
    const end = Math.max(Date.now(), plot.data[0].x.at(-1) ?? 0);
    Plotly.relayout(plot, { "xaxis.range": [end - windowMs, end] });
}


function setLiveChartData(chartId, start, end, x, ys, averaged) {
    // Replaces the chart's data with a range loaded by `loadLiveChartView`
    const plot = getLiveChart(chartId);
    const chart = plot?.liveChart;
    // skip responses for older requests (e.g. while quickly zooming)
    const pending = chart?.pending;
    if (!pending || pending[0] !== start || pending[1] !== end) return;

    chart.pending = null;
    chart.loaded = [start ?? -Infinity, end ?? Infinity];
    chart.averaged = averaged;
    Plotly.restyle(
        plot,
        { x: ys.map(() => x), y: ys },
        ys.map((_, i) => i),
    );
    // Blank while an older range is shown. When there's no data, any new
    // point must come after the start.
    chart.input.value = end === null ? (x.at(-1) ?? start ?? 0) : "";
}


function extendLiveChart(chartId, x, ys) {
    // Adds new points to a live chart, which are sent when the component refreshes
    const plot = getLiveChart(chartId);
    const chart = plot?.liveChart;
    if (!chart || chart.input.value === "") return;

    // skip points the chart already has (e.g. from a load that just finished)
    const newest = Number(chart.input.value);
    const first = x.findIndex((time) => time > newest);
    if (first === -1) return;
    x = x.slice(first);
    ys = ys.map((y) => y.slice(first));

    // the view follows the latest points, unless the user moved back in time
    const xaxis = plot._fullLayout.xaxis;
    const [viewStart, viewEnd] = getLiveChartRange(plot);
    const isFollowing = !xaxis.autorange && viewEnd >= newest;

    const isFull = plot.data[0].x.length + x.length > LIVE_CHART_MAX_POINTS;
    Plotly.extendTraces(
        plot,
        { x: ys.map(() => x), y: ys },
        ys.map((_, i) => i),
        LIVE_CHART_MAX_POINTS,
    );
    // past the max, the oldest points are dropped and need a reload
    if (isFull) chart.loaded[0] = plot.data[0].x[0];
    chart.input.value = x.at(-1);

    if (isFollowing) {
        const end = Math.max(viewEnd, x.at(-1));
        Plotly.relayout(plot, { "xaxis.range": [end - (viewEnd - viewStart), end] });
    }
}
