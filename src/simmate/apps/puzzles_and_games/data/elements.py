from pathlib import Path

import pandas

_data = pandas.read_csv(Path(__file__).parent / "elements.csv")

ELEMENTS: list[dict] = (
    _data.astype(object).where(_data.notna(), None).to_dict("records")
)
"""
The properties of all 118 elements, sorted by atomic number. Values that have
not been measured are None (e.g. the electronegativity of helium).

Prices (USD/kg) are from the `price_catalog` app's Wikipedia snapshot, and
everything else is from pymatgen. Units are g/mol for mass, kg/m3 for density
(as a solid), K for melting and boiling points, and the Pauling scale for
electronegativity.
"""

ALTERNATE_NAMES = {
    "aluminium": "aluminum",
    "sulphur": "sulfur",
    "caesium": "cesium",
    "wolfram": "tungsten",
}


def find_element(text: str) -> dict | None:
    """
    Finds an element from its name or symbol, in any letter case. Gives None if
    nothing matches.
    """
    text = (text or "").strip().lower()
    text = ALTERNATE_NAMES.get(text, text)
    for element in ELEMENTS:
        if text in [element["symbol"].lower(), element["name"].lower()]:
            return element
    return None
