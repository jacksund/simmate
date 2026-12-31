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
electronegativity. Categories are the css classes that color the website's
periodic table (see `htmx/input_elements/periodic_table_style.html`).
"""

ALTERNATE_NAMES = {
    "aluminum": "aluminium",
    "sulphur": "sulfur",
    "cesium": "caesium",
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


def find_similar_elements(text: str) -> list[dict]:
    """
    Finds the elements whose names are closest to a misspelled one. More than one
    is given when they are equally close (e.g. "aron" is one typo away from both
    argon and iron), and none when nothing is close enough.
    """
    text = (text or "").strip().lower()
    # short words are too easily turned into an unrelated element
    if len(text) < 4:
        return []
    max_typos = 1 if len(text) < 8 else 2
    names = [element["name"].lower() for element in ELEMENTS] + list(ALTERNATE_NAMES)
    typos = {name: _count_typos(text, name) for name in names}
    fewest = min(typos.values())
    if fewest > max_typos:
        return []
    # an element can match by both of its names
    matches = [find_element(name) for name in names if typos[name] == fewest]
    return list({element["number"]: element for element in matches}.values())


def _count_typos(a: str, b: str) -> int:
    """
    Counts the letters to add, drop, replace, or swap with their neighbor to turn
    one word into another (the "optimal string alignment" distance).
    """
    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i]
        for j in range(1, len(b) + 1):
            is_different = a[i - 1] != b[j - 1]
            cost = min(
                rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + is_different
            )
            if i > 1 and j > 1 and a[i - 2 : i] == b[j - 1] + b[j - 2]:
                cost = min(cost, rows[i - 2][j - 2] + 1)
            row.append(cost)
        rows.append(row)
    return rows[-1][-1]
