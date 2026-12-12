import json
import urllib
from datetime import date, datetime

from django import template
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.safestring import mark_safe
from plotly.graph_objects import Figure

from simmate.website.utils import hash_options

from ..utils import get_component

register = template.Library()


def _get_input_label(name: str, label: str) -> str:
    return label if label else name.replace("_", " ").title()


def _is_input_required(context, required: bool) -> bool:
    # Search and update-many forms only use the inputs that are filled in, so
    # nothing is required in them (even if it is when creating an entry). The
    # label of a required input is marked with a "*".
    component = context.get("component")
    component_type = getattr(component, "component_type", None)
    return required and component_type not in ["search", "update_many"]


def _get_input_value(context, name: str) -> any:
    component = context.get("component")
    if not component:
        return context.get(name)

    # Priority of where we grab the value from:
    # 1. explicit override in the template context
    # 2. the component's form data (current state of the form)
    # 3. the component's attribute (default value)
    # 4. the component's table entry (value from the database)
    if name in context:
        return context[name]
    elif name in component.form_data:
        return component.form_data[name]
    elif hasattr(component, name):
        return getattr(component, name)
    elif (
        hasattr(component, "table_entry")
        and component.table_entry is not None
        and hasattr(component.table_entry, name)
        and getattr(component.table_entry, name) is not None
    ):
        return getattr(component.table_entry, name)
    else:
        return None


def _get_input_options(context, name, options=None):
    if options:
        return options

    component = context.get("component")
    if not component:
        return []

    default_name = f"{name}_options"
    if default_name in context:
        options = context[default_name]
    elif hasattr(component, default_name):
        options = getattr(component, default_name)
    elif default_name in component.form_data:
        options = component.form_data[default_name]
    elif hasattr(component, "table") and hasattr(component.table, default_name):
        options = getattr(component.table, default_name)
    else:
        options = []
    return options


# -----------------------------------------------------------------------------


@register.inclusion_tag(filename="htmx/cdn.html")
def htmx_cdn_script():
    return  # html is static so no vars passed


@register.simple_tag(takes_context=True)
def htmx_component(context: dict, component_name: str, **kwargs):
    component_class = get_component(component_name)
    component = component_class(context=context, **kwargs)
    return render_to_string(
        template_name=component.template_name,
        context=component.get_context(),
        request=getattr(context, "request", None),
    )


@register.inclusion_tag("htmx/js_actions.html")
def htmx_js_actions(actions):
    return {"actions": json.dumps(actions)}


@register.inclusion_tag(filename="htmx/loading_spinner.html")
def htmx_loading_spinner():
    return  # html is static so no vars passed


@register.inclusion_tag(
    filename="htmx/input_elements/refresh.html",
    takes_context=True,
)
def htmx_refresh(
    context: dict,
    refresh_loop: str = "5s",
    method_name: str = None,
    include: str = None,
    target: str = None,
    indicator: str = "#loading-spinner-corner",
    **method_kwargs,
):
    method_kwargs = urllib.parse.urlencode(method_kwargs)
    component = context.get("component")
    # skip polling while the browser tab is hidden
    trigger = f"every {refresh_loop} [document.visibilityState === 'visible']"
    return locals()


@register.inclusion_tag(
    filename="htmx/post_action.html",
    takes_context=True,
)
def htmx_post(
    context: dict,
    component_id: str = None,
    target: str = None,
    include: str = None,
    trigger: str = "change",
    javascript_only: str = False,
    method_name: str = None,
    method_kwargs: dict = None,
    indicator: str = "#loading-spinner-corner",
):
    if not component_id:
        # We may be in a nested context (e.g. htmx_post is called inside another
        # inclusion tag's template), so we look for 'component' in the context
        # or the original context if it's tucked away under a 'context' key.
        component = context.get("component")
        if not component and "context" in context:
            component = context["context"].get("component")

        if component:
            component_id = component.component_id

    if method_kwargs and isinstance(method_kwargs, dict):
        import urllib.parse

        method_kwargs = urllib.parse.urlencode(method_kwargs)

    if not target:
        target = f"#{component_id}"
    if not include:
        include = f"#{component_id}"
    swap = "outerHTML settle:0" if not javascript_only else "none"
    return locals()


# -----------------------------------------------------------------------------


@register.inclusion_tag(
    filename="htmx/input_elements/text_input.html",
    takes_context=True,
)
def htmx_text_input(
    context: dict,
    name: str,
    label: str = None,
    show_label: bool = True,
    help_text: str = None,
    placeholder: str = "Enter value...",
    max_length: int = None,
    disabled: bool = False,
    dynamically_set: bool = False,
    defer: bool = True,
    required: bool = False,
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a single-line text input widget.
    """
    label = _get_input_label(name, label)
    required = _is_input_required(context, required)
    current_value = _get_input_value(context, name)
    component = context.get("component")
    return locals()


@register.inclusion_tag(
    filename="htmx/input_elements/text_area.html",
    takes_context=True,
)
def htmx_text_area(
    context: dict,
    name: str,
    label: str = None,
    show_label: bool = True,
    help_text: str = None,
    placeholder: str = "Enter details...",
    ncols: int = 30,
    nrows: int = 4,
    defer: bool = True,
    required: bool = False,
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a multi-line text input widget.
    """
    label = _get_input_label(name, label)
    required = _is_input_required(context, required)
    current_value = _get_input_value(context, name)
    component = context.get("component")
    return locals()


@register.inclusion_tag(
    filename="htmx/input_elements/number_input.html",
    takes_context=True,
)
def htmx_number_input(
    context: dict,
    name: str,
    label: str = None,
    show_label: bool = True,
    help_text: str = None,
    placeholder: str = None,
    maximum: float = None,
    minimum: float = None,
    is_int: bool = False,
    step_size: float = None,
    defer: bool = True,
    required: bool = False,
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a numeric input widget.
    """
    label = _get_input_label(name, label)
    required = _is_input_required(context, required)
    current_value = _get_input_value(context, name)

    if not step_size:
        step_size = 1 if is_int else "any"

    if not placeholder:
        placeholder = "123" if is_int else "0.123"

    component = context.get("component")
    return locals()


@register.inclusion_tag(
    filename="htmx/input_elements/date_input.html",
    takes_context=True,
)
def htmx_date_input(
    context: dict,
    name: str,
    label: str = None,
    show_label: bool = True,
    help_text: str = None,
    placeholder: str = None,
    maximum: str = None,  # e.g. "2026-07-13" (or "2026-07-13T14:30" if include_time)
    minimum: str = None,
    include_time: bool = False,  # renders a datetime-local input instead of date
    defer: bool = True,
    required: bool = False,
    disabled: bool = False,
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a date input widget (or a datetime input when `include_time=True`).
    Uses the browser-native <input type="date"> so no extra JS library is needed.
    """
    label = _get_input_label(name, label)
    required = _is_input_required(context, required)
    current_value = _get_input_value(context, name)
    # Date inputs only accept ISO text (e.g. "2026-12-31"), not the localized
    # text that django renders for date objects (e.g. from a table entry)
    if isinstance(current_value, datetime) and timezone.is_aware(current_value):
        current_value = timezone.localtime(current_value)
    if isinstance(current_value, date):
        current_value = current_value.strftime(
            "%Y-%m-%dT%H:%M" if include_time else "%Y-%m-%d"
        )
    component = context.get("component")
    return locals()


@register.inclusion_tag(
    filename="htmx/input_elements/checkbox.html",
    takes_context=True,
)
def htmx_checkbox(
    context: dict,
    name: str,
    label: str = None,
    show_label: bool = True,
    help_text: str = None,
    side_text: str = "Yes/True",
    defer: bool = True,
    required: bool = False,
    switch_mode: bool = True,
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a checkbox widget.
    """
    label = _get_input_label(name, label)
    required = _is_input_required(context, required)
    current_value = _get_input_value(context, name)
    component = context.get("component")
    return locals()


@register.inclusion_tag(
    filename="htmx/input_elements/radio.html",
    takes_context=True,
)
def htmx_radio(
    context: dict,
    name: str,
    options: list[tuple[any, str]] = [],
    label: str = None,
    show_label: bool = True,
    defer: bool = True,
    required: bool = False,
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a radio select widget.
    """
    label = _get_input_label(name, label)
    required = _is_input_required(context, required)
    options = _get_input_options(context, name, options)
    initial_value = _get_input_value(context, name)

    # check whether the list of options is a simple list or a list of tuples.
    # If it is the latter, then we have a list of (value, display) options, which
    # is commonly used when foreign keys are involved. For example with users,
    # where options are given as [(1, "jacksund"), (2, "janedoe"), ...]
    if options and isinstance(options[0], (list, tuple)):
        tuple_mode = True  # we assume they have the correct format

    component = context.get("component")
    return locals()


@register.inclusion_tag(
    filename="htmx/input_elements/button_select.html",
    takes_context=True,
)
def htmx_button_select(
    context: dict,
    name: str,
    options: list[tuple[any, str]] = [],
    label: str = None,
    show_label: bool = True,
    defer: bool = True,
    required: bool = False,
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a button select widget (i.e., a button group of options)
    """
    label = _get_input_label(name, label)
    required = _is_input_required(context, required)
    options = _get_input_options(context, name, options)
    initial_value = _get_input_value(context, name)

    # check whether the list of options is a simple list or a list of tuples.
    # If it is the latter, then we have a list of (value, display) options, which
    # is commonly used when foreign keys are involved. For example with users,
    # where options are given as [(1, "jacksund"), (2, "janedoe"), ...]
    if options and isinstance(options[0], (list, tuple)):
        tuple_mode = True  # we assume they have the correct format

    component = context.get("component")
    return locals()


@register.inclusion_tag(
    filename="htmx/input_elements/selectbox.html",
    takes_context=True,
)
def htmx_selectbox(
    context: dict,
    name: str,
    options: list[str] = [],
    label: str = None,
    show_label: bool = True,
    placeholder: str = "Select an option...",
    help_text: str = None,
    dynamic_options: bool = False,
    allow_custom_input: bool = False,
    multiselect: bool = False,
    defer: bool = True,
    required: bool = False,
    method_name: str = None,  # fxn_to_call -- presumes defer=False
    include: str = None,
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a selectbox widget.
    """
    label = _get_input_label(name, label)
    required = _is_input_required(context, required)
    if label.endswith(" Id"):
        label = label[:-3]
    elif label.endswith(" Ids"):
        label = label[:-4]

    options = _get_input_options(context, name, options)
    initial_value = _get_input_value(context, name)

    # check whether the list of options is a simple list or a list of tuples.
    # If it is the latter, then we have a list of (value, display) options, which
    # is commonly used when foreign keys are involved. For example with users,
    # where options are given as [(1, "jacksund"), (2, "janedoe"), ...]
    if options and isinstance(options[0], (list, tuple)):
        tuple_mode = True  # we assume they have the correct format

    if method_name:
        defer = False

    # Needed because select2 is within an "ignore" div but we also want to
    # replace the full select box if the options are changed at all
    if dynamic_options:
        options_hash = hash_options(options)

    # BUG-FIX
    # the searchbar breaks when the dropdown is in a model or offcanvas. So
    # this must be set to patch that via the `data-dropdown-parent` attr
    component = context["component"]
    popout_parent_id = {
        "searchpopout": "offcanvasQuickSearch",
        "updatemanypopout": "offcanvasUpdater",
        "createpopout": "offcanvasAddEntry",
        # a second create popout on the same page (e.g. the inventory dashboard)
        "requestpopout": "offcanvasNewRequest",
    }.get(component.component_key, None)

    return locals()


@register.inclusion_tag(
    filename="htmx/input_elements/button.html",
    takes_context=True,
)
def htmx_button(
    context: dict,
    method_name: str,  # fxn_to_call. "submit" is special case
    label: str = None,
    show_label: bool = True,
    theme: str = "primary",
    icon: str = None,
    icon_right: bool = False,
    small: bool = False,
    javascript_only: bool = False,
    include: str = None,
    target: str = None,
    grouped: bool = False,
    indicator: str = "#loading-spinner-corner",
    **method_kwargs,
):
    """
    Display a button widget.
    """
    if not label:
        label = method_name.replace("_", " ").title()

    method_kwargs = urllib.parse.urlencode(method_kwargs)

    component = context.get("component")

    return locals()


# -----------------------------------------------------------------------------

# chemistry-specific inputs


@register.inclusion_tag(
    filename="htmx/input_elements/molecule_input.html",
    takes_context=True,
)
def htmx_molecule_input(
    context: dict,
    name: str = "molecule",
    label: str = None,
    show_label: bool = True,
    help_text: str = None,
    load_button: bool = True,
    defer: bool = True,
    many_molecules: bool = False,
    export_format: str = "mol",  # or 'smiles'
    # TODO:
    # initial_value: bool = None,
    #
    ### there are several input format options for molecules
    ### and by default only the sketcher is enabled
    #
    # Mol sketcher input (chemdraw or ketcher js)
    allow_sketcher_input: bool = True,
    sketcher_input_label: str = "Draw Molecule",
    # Mol text input (text_area)
    allow_text_input: bool = False,
    text_input_label: str = "Paste Molecule Text",
    # Reference input (text_input)
    allow_reference_input: bool = False,
    reference_input_label: str = "Molecule Ref. ID",
    reference_input_placeholder: str = "12345",
    # Custom input (text_input)
    allow_custom_input: bool = False,
    custom_input_label: str = "Custom Input",
    custom_input_placeholder: str = "12345",
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a ChemDraw.js (or Ketcher.js) input widget.
    """
    label = _get_input_label(name, label)
    molecule = _get_input_value(context, name)

    sketcher_input_name = f"{name}__molecule_sketcher"
    text_input_name = f"{name}__molecule_text"
    reference_input_name = f"{name}__molecule_reference"
    custom_input_name = f"{name}__molecule_custom"

    show_option_labels = [
        allow_sketcher_input,
        allow_text_input,
        allow_reference_input,
        allow_custom_input,
    ].count(True) > 1
    if show_option_labels:
        noption = 1
        if allow_custom_input:
            custom_input_label = f"Option {noption}: {custom_input_label}"
            noption += 1
        if allow_reference_input:
            reference_input_label = f"Option {noption}: {reference_input_label}"
            noption += 1
        if allow_text_input:
            text_input_label = f"Option {noption}: {text_input_label}"
            noption += 1
        if allow_sketcher_input:
            sketcher_input_label = f"Option {noption}: {sketcher_input_label}"
            noption += 1

    component = context["component"]
    # TODO: use f"{name}__molecule_matches"
    molecule_matches = getattr(component, "molecule_matches", None)

    return locals()


@register.inclusion_tag(
    filename="htmx/input_elements/structure_input.html",
    takes_context=True,
)
def htmx_structure_input(
    context: dict,
    name: str = "structure",
    label: str = None,
    show_label: bool = True,
    help_text: str = None,
    allow_file_input: bool = True,
    allow_database_input: bool = False,
):
    """
    Display a structure input widget.
    """
    label = _get_input_label(name, label)
    structure = _get_input_value(context, name)

    file_name = f"{name}__file"
    url_name = f"{name}__url"
    database_id_name = f"{name}__database_id"
    database_table_name = f"{name}__database_table"

    component = context["component"]
    viewer_id = f"{name}-{component.component_id}-viewer"

    database_table_options = getattr(component, "database_table_options", [])

    return locals()


# -----------------------------------------------------------------------------


@register.inclusion_tag(
    filename="htmx/input_elements/file_upload.html",
    takes_context=True,
)
def htmx_file_upload(
    context: dict,
    name: str,
    label: str = None,
    show_label: bool = True,
    help_text: str = None,
    max_size: int = 10,  # in MB
    disabled: bool = False,
    defer: bool = False,
    file_type: str = None,  # only accept CSV files. Comma sep for others
    allow_multiple: bool = False,
    indicator: str = "#loading-spinner-corner",
):
    """
    Display a file upload widget.
    """
    label = _get_input_label(name, label)
    component = context.get("component")
    return locals()


@register.simple_tag
def htmx_plotly_figure(
    figure: Figure,
    div_id: str = None,
    show_modebar: bool = True,
) -> str:
    """
    Converts a plotly figure object to an html element for the frontend.

    By default, the div gets a random id so that plotly rebuilds the figure
    (and its toolbar) whenever htmx swaps it in. For live charts that keep
    their zoom while updating, use `htmx_live_chart` instead.
    """
    figure_html = figure.to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id=div_id,
        config=None if show_modebar else {"displayModeBar": False},
    )
    return mark_safe(figure_html)


@register.inclusion_tag("htmx/live_chart.html", takes_context=True)
def htmx_live_chart(context: dict, name: str, buttons: bool = True):
    """
    Displays one of the component's live time-series charts, along with
    buttons to jump to a window of time (1h, 1d, etc.). The component must use
    the `LiveCharts` mixin, which sets up and updates the chart.

    Args:
        name: The name of the chart, from the component's `live_charts`.
        buttons: Whether to show the buttons above the chart. Set this to
            False to place them elsewhere with `htmx_live_chart_buttons`.
    """
    chart = context["live_charts"][name]
    if not chart.get("figure"):
        # the browser already has the chart, which htmx keeps in place
        return {"chart": chart}

    figure_html = chart["figure"].to_html(
        full_html=False,
        include_plotlyjs=False,
        # double-clicking shows all of the data (instead of the first range
        # shown, which is out of date once the chart moves along)
        config={"displayModeBar": False, "doubleClick": "autosize"},
    )
    return {
        "component": context["component"],
        "name": name,
        "chart": chart,
        "buttons": buttons,
        "figure_html": mark_safe(figure_html),
    }


@register.inclusion_tag("htmx/live_chart_buttons.html", takes_context=True)
def htmx_live_chart_buttons(context: dict, name: str):
    """
    Displays the drag mode and time window buttons of one of the component's
    live charts, for placing them away from the chart (e.g. beside a reading).
    Pair this with `{% htmx_live_chart name buttons=False %}`.

    Args:
        name: The name of the chart, from the component's `live_charts`.
    """
    return {"chart": context["live_charts"][name]}


# -----------------------------------------------------------------------------


@register.inclusion_tag(
    filename="htmx/input_elements/periodic_table.html",
    takes_context=True,
)
def htmx_periodic_table_input(
    context: dict,
    name: str = "composition",
):
    """
    Display an interactive periodic table to select elements.
    """
    current_value = _get_input_value(context, name) or ""
    selected_elements = [e for e in current_value.split("-") if e]
    component = context.get("component")
    return locals()


# TODO

# @register.inclusion_tag(
#     filename="core/input_elements/search_box.html",
#     takes_context=True,
# )
# def search_box(
#     context: dict,
#     name: str,  # text input
#     label: str = None,
#     show_label: bool = True,
#     help_text: str = None,
#     placeholder: str = "Type value...",
#     max_length: int = None,
#     disabled: bool = False,
#     # for button
#     button_name: str = None,
#     button_theme: str = "primary",
#     button_icon: str = "search",
#     # for selectbox
#     show_selectbox: bool = False,
#     selectbox_name: str = None,
#     selectbox_options: list = None,
# ):
#     """
#     Display a input group that includes a drop down menu (optional),
#     a text input, and a button all together.
#     """
#     if not label:
#         label = name.replace("_", " ").title()

#
#     if show_selectbox and not selectbox_name:
#         selectbox_name = f"{name}_type"
#
#     if show_selectbox and not selectbox_options:
#         selectbox_options = context.get(f"{selectbox_name}_options", [])
#
#     if not button_name:
#         button_name = f"set_{name}"
#
#     return locals()
