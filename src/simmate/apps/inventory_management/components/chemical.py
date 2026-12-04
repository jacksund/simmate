from django.db.models import Q

from simmate.toolkit import Molecule as ToolkitMolecule
from simmate.website.data_explorer.components import QuickSearchComponent
from simmate.website.htmx.components import MoleculeInput
from simmate.website.htmx.components.mixins import PeriodicTableInput

from ..datastores import SubstanceDatastore
from ..models import Mixture, MixtureComponent, Substance


class ChemicalInput(MoleculeInput, PeriodicTableInput):
    """
    Adds a "Chemical" section to a create form, where the user searches for
    an existing substance or mixture and selects it, or describes a new one.
    This is used by the "Register Container" and "New Request" forms, along
    with the `inventory_management/for_form/chemical_section.html` template.

    What was selected is stored as the `contents_mode`, which is one of
    "existing_substance", "new_substance", "existing_mixture", "new_mixture",
    or None (nothing selected yet). New mixture inputs are prefixed with
    "mixture__" so that they are not mistaken for columns of the form's table.

    Components should:
        - add `chemical_post_data_mappings` to their `post_data_mappings`
        - set `search_query` to "" and call `clear_contents` on mount
        - call `check_chemical` and `save_chemical` when the form is submitted
    """

    chemical_post_data_mappings = {
        # can otherwise be parsed to an int (e.g. a typed ID like "123")
        "search_query": str,
        # each mixture component row gives one entry to these lists. They stay
        # as str so that blank rows can be parsed
        "component_substances": list[str],
        "component_roles": list[str],
        "component_amounts": list[str],
        "component_units": list[str],
    }

    mixture__mixture_type_options = Mixture.mixture_type_options

    search_results: dict = None
    """
    The substances and mixtures that match the `search_query` (see `run_search`).
    """

    is_from_description: bool = False
    """
    Whether the form was just filled in from the `search_query` by
    `run_search` (from a description), so the user is asked to review it.
    """

    active_panel: str = None
    """
    The search helper that is open below the search bar ("examples",
    "periodic_table", or "sketcher"), if any. These are the same helpers as the
    quick search (see `QuickSearchComponent`).
    """

    search_examples = [
        # (section, icon, [(label, query), ...])
        (
            "IDs & Names",
            "upc",
            [
                ("BCD-012-3456", "BCD-012-3456"),
                ("BCDF-123 (mixture)", "BCDF-123"),
                ("DMSO", "DMSO"),
            ],
        ),
        ("Formulas & Systems", "funnel", [("NaCl", "NaCl"), ("Li-Co-O", "Li-Co-O")]),
        ("SMILES Strings", "hexagon", [("CCO (Ethanol)", "CCO")]),
        (
            "Descriptions",
            "chat-text",
            [
                (
                    "0.1M solution of NaCl in water",
                    "0.1M solution of NaCl in water",
                )
            ],
        ),
    ]
    """
    The example searches shown in the "examples" panel.
    """

    # -------------------------------------------------------------------------

    # Searching

    def toggle_panel(self):
        """
        Opens or closes one of the search helpers (see `active_panel`).
        """
        panel = self.post_data.get("panel")
        self.active_panel = None if self.active_panel == panel else panel

    def set_example(self):
        """
        Searches for one of the examples in the "examples" panel.
        """
        self.form_data["search_query"] = self.post_data.get("query", "")
        self.active_panel = None
        self.run_search()

    def on_change_hook__sketch__molecule_sketcher(self):
        # The sketcher fills the search bar with the drawn molecule's SMILES.
        # The sketch is kept in the form (rather than loaded and popped like
        # other molecule inputs) so that it only replaces the search when the
        # drawing changes.
        sketch = self.form_data.get("sketch__molecule_sketcher")
        try:
            smiles = ToolkitMolecule.from_dynamic(sketch).to_smiles()
        except Exception:
            return  # e.g. an empty or unfinished drawing
        if smiles:
            self.form_data["search_query"] = smiles

    def run_search(self, parse_descriptions: bool = True):
        """
        Finds the substances and mixtures that match the `search_query`, which
        can be a substance or mixture ID, a name, a formula, or a SMILES.

        Queries that match nothing (and aren't an ID, formula, or SMILES) are
        treated as a plain-text description, such as "0.1M solution of NaCl in
        water". The description is parsed to fill in the form, where a single
        substance is then searched for like any other query and a mixture is
        filled in as a new mixture.

        Args:
            parse_descriptions: Whether to parse queries that match nothing as
                a description. This is turned off when searching for the
                substance of a parsed description, so it is only parsed once.
        """
        query = str(self.form_data.get("search_query") or "").strip()
        self.is_from_description = False
        if not query:
            self.search_results = None
            return

        # Substances are searched the same way as the quick search
        search_field, value = QuickSearchComponent.parse_query(
            query,
            substance_table=Substance,
        )
        if search_field == "id":
            try:
                # follows merged IDs and loads datastore-only substances
                substances = [Substance.get_by_id(value)]
            except Substance.DoesNotExist:
                substances = []
        else:
            url_filter = QuickSearchComponent.substance_filters[search_field]
            substances = list(
                Substance.objects.filter(**{url_filter: value})
                .select_related("molecule", "structure")
                .order_by("id")[:5]
            )

        # Mixtures match by their ID or name, or by containing one of the
        # substances found (e.g. "NaCl" finds a 0.1 M NaCl solution)
        mixtures = []
        try:
            mixtures.append(Mixture.get_by_display_id(query))
        except Mixture.DoesNotExist:
            pass
        mixtures += (
            Mixture.objects.filter(
                Q(common_name__icontains=query) | Q(substances__in=substances)
            )
            .exclude(id__in=[mixture.id for mixture in mixtures])
            .prefetch_related("substances")
            .distinct()
            .order_by("-id")[:5]
        )

        self.search_results = dict(
            query=query,
            substances=substances,
            mixtures=mixtures,
            # SMILES that aren't registered yet can be registered as new
            is_new_smiles=search_field == "inchi_key" and not substances,
        )
        if self.search_results["is_new_smiles"]:
            # there is nothing else to pick, so go straight to the new substance
            self.select_new_substance()
            return
        if not parse_descriptions or search_field != "name" or substances or mixtures:
            return

        # Nothing matched, so the query is parsed as a description (by an llm)
        from ..ai import parse_container_description

        parsed = parse_container_description(query)

        self.clear_contents()

        if parsed.get("contents_type") == "substance" and parsed.get("substance"):
            # a single substance is looked up like any other search
            self.form_data["search_query"] = parsed["substance"]
            self.run_search(parse_descriptions=False)

        elif parsed.get("contents_type") == "mixture":
            self.form_data["contents_mode"] = "new_mixture"
            mixture = parsed.get("mixture") or {}
            for key in ["mixture_type", "common_name", "description"]:
                if mixture.get(key):
                    self.form_data[f"mixture__{key}"] = mixture[key]
            for component in mixture.get("components") or []:
                for key, form_key in [
                    ("substance", "component_substances"),
                    ("role", "component_roles"),
                    ("amount", "component_amounts"),
                    ("amount_units", "component_units"),
                ]:
                    value = component.get(key)
                    self.form_data[form_key].append(
                        str(value) if value is not None else ""
                    )

            # Existing mixtures that have all of these components are offered
            # in case this mixture is already registered
            rows = [row for row in self.component_rows if row["status"] != "blank"]
            mixtures = []
            if rows and all(row["status"] == "existing" for row in rows):
                matches = Mixture.objects.all()
                for row in rows:
                    matches = matches.filter(substances__id=row["substance_id"])
                mixtures = list(
                    matches.prefetch_related("substances")
                    .distinct()
                    .order_by("-id")[:5]
                )
            self.search_results["mixtures"] = mixtures

        else:
            return  # nothing could be parsed, so "nothing found" is shown

        self.fill_from_description(parsed)
        self.is_from_description = True

    def fill_from_description(self, parsed: dict):
        """
        Called once a description has filled in the chemical (see
        `run_search`), so that a form can fill in its other inputs from it
        too. Nothing else is filled in by default.

        Args:
            parsed: The output of `parse_container_description`.
        """

    # -------------------------------------------------------------------------

    # Selecting

    def select_substance(self, substance_id: str):
        substance = Substance.get_by_id(substance_id)
        self.clear_contents()
        self.form_data["contents_mode"] = "existing_substance"
        self.form_data["substance_id"] = substance.id

    def select_mixture(self, mixture_id: str):
        mixture = Mixture.get_by_display_id(str(mixture_id))
        self.clear_contents()
        self.form_data["contents_mode"] = "existing_mixture"
        self.form_data["mixture_id"] = mixture.display_id

    def select_new_substance(self):
        """
        Uses the SMILES that was searched for as a new substance.
        """
        molecule = ToolkitMolecule.from_smiles(self.search_results["query"])
        self.clear_contents()
        self.form_data["contents_mode"] = "new_substance"
        self.form_data["molecule"] = molecule

    def clear_contents(self):
        """
        Unsets the selected (or new) substance or mixture, so that the user
        can search again. The search results are kept so that the user can go
        back to them.
        """
        for key in [
            "substance_id",
            "mixture_id",
            "molecule",
            "mixture__mixture_type",
            "mixture__common_name",
            "mixture__description",
        ]:
            self.form_data.pop(key, None)
        self.form_data.update(
            contents_mode=None,
            component_substances=[],
            component_roles=[],
            component_amounts=[],
            component_units=[],
        )
        self.is_from_description = False

    @property
    def selected_entry(self) -> Substance | Mixture | None:
        """
        The existing substance or mixture that was selected, if any.
        """
        contents_mode = self.form_data.get("contents_mode")
        if contents_mode == "existing_substance":
            return Substance.get_by_id(self.form_data["substance_id"])
        elif contents_mode == "existing_mixture":
            return Mixture.get_by_display_id(self.form_data["mixture_id"])
        return None

    # -------------------------------------------------------------------------

    # New mixture components

    component_role_options = MixtureComponent.role_options

    component_units_options = MixtureComponent.amount_units_options

    @property
    def component_rows(self) -> list[dict]:
        """
        The rows of the new mixture's components table. Each row's `status`
        is whether its substance is already registered ("existing", with its
        `substance_id`), will be registered when saved ("new"), is not a valid
        substance ID or SMILES ("invalid"), or was left empty ("blank").
        """
        rows = []
        for substance, role, amount, units in zip(
            self.form_data["component_substances"],
            self.form_data["component_roles"],
            self.form_data["component_amounts"],
            self.form_data["component_units"],
        ):
            row = dict(
                substance=substance.strip(),
                role=role,
                amount=amount.strip(),
                units=units,
                substance_id=None,
                inchi_key=None,
            )
            if not row["substance"]:
                row["status"] = "blank"
            elif Substance.validate_id(row["substance"]):
                try:
                    row["substance_id"] = Substance.get_by_id(row["substance"]).id
                    row["status"] = "existing"
                except Substance.DoesNotExist:
                    row["status"] = "invalid"
            else:
                try:
                    molecule = ToolkitMolecule.from_smiles(row["substance"])
                    row["inchi_key"] = molecule.to_inchi_key()
                except Exception:
                    row["status"] = "invalid"
                else:
                    # this is only a preview, as the final match is made by
                    # `SubstanceDatastore.get_or_create_ids` when saved
                    row["substance_id"] = (
                        Substance.objects.filter(molecule__inchi_key=row["inchi_key"])
                        .values_list("id", flat=True)
                        .first()
                    )
                    row["status"] = "existing" if row["substance_id"] else "new"
            rows.append(row)
        return rows

    def add_component(self):
        self.form_data["component_substances"].append("")
        self.form_data["component_roles"].append("")
        self.form_data["component_amounts"].append("")
        self.form_data["component_units"].append("")

    def remove_component(self, index: int):
        self.form_data["component_substances"].pop(index)
        self.form_data["component_roles"].pop(index)
        self.form_data["component_amounts"].pop(index)
        self.form_data["component_units"].pop(index)

    # -------------------------------------------------------------------------

    # Checking and saving

    @property
    def is_chemical_done(self) -> bool:
        """
        Whether a substance or mixture was selected (or a new one was fully
        described). This is only a guide for the user (e.g. to color the form
        sections), and the full checks are in `check_chemical`.
        """
        contents_mode = self.form_data.get("contents_mode")
        if contents_mode == "new_substance":
            return isinstance(self.form_data.get("molecule"), ToolkitMolecule)
        elif contents_mode == "new_mixture":
            rows = [row for row in self.component_rows if row["status"] != "blank"]
            return bool(
                self.form_data.get("mixture__mixture_type")
                and rows
                and all(row["status"] != "invalid" for row in rows)
            )
        return contents_mode is not None

    def check_chemical(self):
        """
        Adds to the `form_errors` if the substance or mixture is missing or
        has invalid inputs.
        """
        contents_mode = self.form_data.get("contents_mode")
        if not contents_mode:
            self.form_errors.append(
                "Search for and select a substance or mixture, or start a new one."
            )
        elif contents_mode == "new_substance":
            if not isinstance(self.form_data.get("molecule"), ToolkitMolecule):
                self.form_errors.append("Search for the new substance's SMILES.")
        elif contents_mode == "new_mixture":
            if not self.form_data.get("mixture__mixture_type"):
                self.form_errors.append("Give the type of the new mixture.")
            rows = [row for row in self.component_rows if row["status"] != "blank"]
            if not rows:
                self.form_errors.append("Add at least one component to the mixture.")
            # Each substance can only be listed once (see MixtureComponent).
            # New SMILES are compared by their InChIKey
            seen = set()
            for row in rows:
                name = row["substance"]
                if row["status"] == "invalid":
                    self.form_errors.append(
                        f"Mixture component '{name}' is not a substance ID or valid SMILES."
                    )
                    continue
                key = row["substance_id"] or row["inchi_key"]
                if key in seen:
                    self.form_errors.append(
                        f"Mixture component '{name}' is listed more than once."
                    )
                seen.add(key)
                if row["amount"]:
                    try:
                        float(row["amount"])
                    except ValueError:
                        self.form_errors.append(
                            f"The amount of '{name}' must be a number (got '{row['amount']}')."
                        )
                    if not row["units"]:
                        self.form_errors.append(
                            f"Give the units for the amount of '{name}'."
                        )

    def save_chemical(self) -> tuple[str | None, Mixture | None]:
        """
        Gives the selected substance or mixture, and registers it first if it
        is new (along with any new substances of a new mixture). This should
        be called in the same transaction that saves the rest of the form.

        Returns:
            The ID of the substance and the mixture, where one is always None.
        """
        user_id = self.request.user.id
        contents_mode = self.form_data["contents_mode"]

        if contents_mode == "existing_substance":
            return Substance.get_by_id(self.form_data["substance_id"]).id, None

        elif contents_mode == "new_substance":
            # This is the single entry point for registering substances, and
            # it gives the existing ID if one is already registered
            substance_id = SubstanceDatastore.get_or_create_id(
                molecule=self.form_data["molecule"],
                registered_by_id=user_id,
            )
            return substance_id, None

        elif contents_mode == "existing_mixture":
            return None, Mixture.get_by_display_id(self.form_data["mixture_id"])

        mixture = Mixture.objects.create(
            id_prefix=Mixture.generate_id_prefix(),
            mixture_type=self.form_data["mixture__mixture_type"],
            common_name=self.form_data.get("mixture__common_name"),
            description=self.form_data.get("mixture__description"),
        )
        # Components given by ID are already registered, and the SMILES are
        # registered all at once (if needed)
        rows = [row for row in self.component_rows if row["status"] != "blank"]
        smiles_rows = [
            row for row in rows if not Substance.validate_id(row["substance"])
        ]
        if smiles_rows:
            new_ids = SubstanceDatastore.get_or_create_ids(
                [
                    dict(molecule=row["substance"], registered_by_id=user_id)
                    for row in smiles_rows
                ]
            )
            for row, new_id in zip(smiles_rows, new_ids):
                row["substance_id"] = new_id
        MixtureComponent.objects.bulk_create(
            [
                MixtureComponent(
                    mixture=mixture,
                    substance_id=row["substance_id"],
                    role=row["role"] or None,
                    amount=float(row["amount"]) if row["amount"] else None,
                    amount_units=row["units"] or None,
                )
                for row in rows
            ]
        )
        return None, mixture
