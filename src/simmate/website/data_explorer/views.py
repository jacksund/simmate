from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render

from simmate.apps.rdkit.models import Molecule
from simmate.config import settings
from simmate.database.core import DatabaseTable
from simmate.website.data_explorer.components import TableComponent
from simmate.website.htmx.utils import get_component
from simmate.website.utils import get_pagination_urls

# -----------------------------------------------------------------------------


def get_data_explorer_components() -> dict:
    """
    Uses the settings to build out Data sections + associated list of components
    within each section.
    """
    data_config = {}
    for section_name, entry_list in settings.website.data.items():
        data_config[section_name] = []
        for name in entry_list:
            component = get_component(name)
            data_config[section_name].append(component)
    return data_config


# We build this dict up front to reduce overhead on all API calls.
_SAFE_COMPONENTS = {
    component.table.table_name: component
    for section_name, components in get_data_explorer_components().items()
    for component in components
}


def get_component_safe(table_name: str) -> type[TableComponent]:
    """
    Grabs the data explorer component for a table name. Names that are not
    allowed via the `website.data` setting (e.g. a typo in the URL) give a 404.
    """
    if table_name not in _SAFE_COMPONENTS:
        raise Http404(f"Unknown table: '{table_name}'")
    return _SAFE_COMPONENTS[table_name]


def get_table_safe(table_name: str) -> DatabaseTable:
    """
    Utilitiy to grab the relevant database table using the table name or import path.

    Note, this only grabs tables from what is allowed via the `website.data`
    setting. We don't use the `get_table` utility, which is permissionless -- as
    that could grab sensitive tables, such as those with API keys or passwords
    hashes.
    """
    component = get_component_safe(table_name)
    return component.table


def get_table_entry_safe(table_name: str, table_entry_id: str | int) -> DatabaseTable:
    """
    Grabs the relevant table entry using the request using the pk/id. This
    uses the table's `get_web_queryset`, so its related rows and annotations
    are loaded (and rows hidden from the UI give a 404).
    """
    table = get_table_safe(table_name)
    return get_object_or_404(table.get_web_queryset(), pk=table_entry_id)


# -----------------------------------------------------------------------------


def home(request):

    from simmate.website.data_explorer.models import TableCount

    # Grab all counts at once to prevent N+1 queries
    counts_dict = dict(TableCount.objects.values_list("table_name", "row_count"))

    # Uses the settings to build out Data sections + associated list of tables
    # within each section. There is also a HIDDEN section that is handled
    # the same here. The html template handles that case separately.
    data_config = get_data_explorer_components()

    # We provide default icons for the built-in sections.
    # Any custom sections will fallback to a default table icon.
    section_icons = {
        "Project Management": "bi-clipboard2-data",
        "Inventory Management": "bi-flask",
        "Lab Automation": "bi-robot",
        "Crystalline Catalogs": "bi-gem",
        "Molecular Catalogs": "bi-nut",
        "Workflow Results": "bi-diagram-3",
        "Business and Finance": "bi-bank",
        "Compute Resources": "bi-pc-display-horizontal",
        "Other": "bi-three-dots",
    }

    sections = []
    for name, datasets in data_config.items():
        if name == "HIDDEN" or not datasets:
            continue
        sections.append(
            {
                "name": name,
                "icon": section_icons.get(name, "bi-table"),
                "datasets": datasets,
            }
        )

    context = {
        "sections": sections,
        "counts_dict": counts_dict,
        "breadcrumbs": ["Data"],
    }
    template = "data_explorer/home.html"
    return render(request, template, context)


def table_about(request, table_name):
    component = get_component_safe(table_name)
    table = component.table
    context = {
        "table": table,
        "table_docs": table.get_table_docs(),
        **getattr(component, "extra_about_context", {}),
        "page_title": table_name,
        "breadcrumbs": ["Data", table_name, "About"],
    }
    template = component.template_names.get("about", "data_explorer/about.html")
    return render(request, template, context)


def table_entries(request, table_name):

    component_class = get_component_safe(table_name)
    component = component_class(component_type="dashboard", request=request)

    # TODO: support datastores
    table = component.table

    # check whether this is a web ui, API, or download request
    view_format = request.GET.get("format", "html")

    if view_format == "html":
        page = table.filter_from_request(request)
        pagination_urls = get_pagination_urls(request, page)
        context = {
            "component": component,
            "table": table,
            "page": page,
            "pagination_urls": pagination_urls,
            "total": page.paginator.count,  # often limited to 10k
            "report": component.get_report(page),
            # "paginator": page.paginator,
            # "entries": page.object_list,  # page.paginator.object_list gives ALL results
            "page_title": table_name,
            "page_title_icon": "bi-database",
            "breadcrumbs": ["Data", component.display_name],
            "title_json_link": True,
            **component.get_extra_table_context(request),
        }
        template = component.template_name
        return render(request, template, context)

    elif view_format == "json":
        page = table.filter_from_request(request)
        pagination_urls = get_pagination_urls(request, page)
        return page.object_list.to_json_response(
            next_url=pagination_urls["next"],
            previous_url=pagination_urls["previous"],
        )

    elif view_format == "csv":
        objects = table.filter_from_request(request, paginate=False)
        return objects.to_csv_response(mode="api")

    elif view_format == "curated-csv":
        objects = table.filter_from_request(request, paginate=False)
        return objects.to_csv_response(mode="curated")

    # TODO: add support for CIF, SDF, and other mol/crystal formats

    else:
        raise Exception(f"Unknown 'format' GET arg given: {view_format}")


def table_entry(request, table_name, table_entry_id):

    component_class = get_component_safe(table_name)
    table_entry = get_table_entry_safe(table_name, table_entry_id)

    # move to proper view function based on requested format
    view_format = request.GET.get("format", "html")  # default is html

    # file downloads can come from a linked object (e.g. a substance's molecule)
    if view_format not in ("html", "json"):
        table_entry = component_class.get_download_entry(table_entry, view_format)
        if table_entry is None:
            raise Http404(f"No '{view_format}' download is available for this entry.")

    if view_format == "html":
        context = {
            "table_entry": table_entry,
            "page_title": "Table Entry",
            "breadcrumbs": [
                "Data",
                component_class.display_name,
                table_entry_id,
            ],
            "title_json_link": True,
            **component_class.get_extra_entry_context(request, table_entry),
        }
        template = component_class.template_names.get(
            "entry", "data_explorer/entry.html"
        )
        return render(request, template, context)

    elif view_format == "json":
        return table_entry.to_json_response()

    elif view_format == "cif":
        content = table_entry.to_toolkit().to(fmt="cif")
        response = HttpResponse(content, content_type="text/plain")
        response["Content-Disposition"] = f'attachment; filename="{table_entry_id}.cif"'
        return response

    elif view_format == "poscar":
        content = table_entry.to_toolkit().to(fmt="poscar")
        response = HttpResponse(content, content_type="text/plain")
        response["Content-Disposition"] = (
            f'attachment; filename="POSCAR_{table_entry_id}"'
        )
        return response

    elif view_format == "sdf":
        content = table_entry.to_toolkit().to_sdf()
        response = HttpResponse(content, content_type="text/plain")
        response["Content-Disposition"] = f'attachment; filename="{table_entry_id}.sdf"'
        return response

    elif view_format == "smiles":
        content = table_entry.smiles
        response = HttpResponse(content, content_type="text/plain")
        response["Content-Disposition"] = f'attachment; filename="{table_entry_id}.smi"'
        return response

    elif view_format == "input":
        content = (
            table_entry.molecule_original
            if isinstance(table_entry, Molecule)
            else table_entry.structure
        )
        response = HttpResponse(content, content_type="text/plain")
        response["Content-Disposition"] = (
            f'attachment; filename="{table_entry_id}_input.txt"'
        )
        return response

    else:
        raise Exception(f"Unknown 'format' GET arg given: {view_format}")


def table_search(request, table_name):
    raise NotImplementedError("Search view still under dev.")


def table_entry_new(request, table_name):

    component_class = get_component_safe(table_name)
    context = {
        "component_name": component_class.component_name,
        "page_title": table_name,
        "page_title_icon": "bi-database",
        "breadcrumbs": ["Data", table_name, "Form"],
    }
    template = getattr(
        component_class,
        "entry_form_template",
        "htmx/full_page_component.html",
    )
    return render(request, template, context)


def table_entry_new_many(request, table_name):
    # We can just use the entry-new view because our underlying htmx form
    # will dynamically determine the form mode using the URL path
    return table_entry_new(request, table_name)


def table_entry_update(request, table_name, table_entry_id):
    # We can just use the entry-new view because our underlying htmx form
    # will dynamically determine the form mode using the URL path
    return table_entry_new(request, table_name)
