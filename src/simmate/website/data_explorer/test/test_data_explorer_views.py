import pytest
from django.urls import reverse
from pytest_django.asserts import assertTemplateUsed


@pytest.mark.django_db
def test_table_list_view(client):
    # grabs f"/data/"
    url = reverse("data_explorer:home")

    response = client.get(url)
    assert response.status_code == 200
    assertTemplateUsed(response, "data_explorer/home.html")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "table_name",
    [
        "AflowPrototype",
        "MatprojStructure",
        "CodStructure",
        "JarvisStructure",
        "OqmdStructure",
    ],
)
def test_table_views(client, table_name):
    # list view

    # grabs f"/workflows/{workflow_type}/"
    url = reverse(
        "data_explorer:table",
        kwargs={"table_name": table_name},
    )

    response = client.get(url)
    assert response.status_code == 200
    assertTemplateUsed(response, "data_explorer/dashboard.html")

    # detail view
    url = reverse(
        "data_explorer:table-entry",
        kwargs={
            "table_name": table_name,
            "table_entry_id": 999,
        },
    )

    response = client.get(url)
    assert response.status_code == 404
    # assertTemplateUsed(response, "data_explorer/entry.html")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "table_name",
    [
        "ChemblDocument",
        "Dynamics",
        "PubChemCompound",
    ],
)
def test_table_views_default_entries_template(client, table_name):
    # these components don't set an "entries" template, so the generic one is used
    url = reverse("data_explorer:table", kwargs={"table_name": table_name})
    response = client.get(url)
    assert response.status_code == 200
    assertTemplateUsed(response, "data_explorer/entries.html")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "view_name, kwargs",
    [
        ("data_explorer:table", {}),
        ("data_explorer:table-about", {}),
        ("data_explorer:table-entry-new", {}),
        ("data_explorer:table-entry", {"table_entry_id": 1}),
    ],
)
def test_unknown_table_views(client, view_name, kwargs):
    url = reverse(view_name, kwargs={"table_name": "NotATable", **kwargs})
    response = client.get(url)
    assert response.status_code == 404
