from simmate.website.data_explorer.components import TableComponent
from simmate.website.htmx.components import MoleculeInput

from ..models import PubChemCompound


class PubChemCompoundComponent(TableComponent, MoleculeInput):
    table = PubChemCompound
    display_name = "PubChem"
    description_short = (
        "The NIH's open chemistry database, with over 100 million compounds "
        "gathered from hundreds of data sources. Only compounds that have been "
        "looked up are listed here, as the full catalog is kept in a separate "
        "datastore."
    )
    template_names = {
        "search": "core/base_data_types/molecule_form.html",
    }

    enabled_component_types = ["dashboard", "entries", "entry", "search"]
