import polars

from simmate.apps.rdkit.models import Molecule
from simmate.config import settings
from simmate.database.core import table_column
from simmate.database.mixins import ThirdPartyData
from simmate.toolkit import Molecule as ToolkitMolecule
from simmate.utils import logger

from ..client import PubChemClient
from ..datastores import PubChemCompoundDatastore


class PubChemCompound(ThirdPartyData, Molecule):
    """
    A compound from [PubChem](https://pubchem.ncbi.nlm.nih.gov/), the NIH's
    open chemistry database.

    PubChem has ~125 million compounds, which is too many to keep in
    Postgres. Instead, the full catalog is in the `PubChemCompoundDatastore`,
    and this table only holds "hot" compounds. These are copied in "lazily"
    when they are looked up with `load_cids`, `search_name`, or
    `search_molecule`. When the datastore is not built, these methods pull
    from the PubChem API instead.

    NCBI places no restrictions on the use or distribution of PubChem data.
    However, some submitters of the original data may claim patent,
    copyright, or other intellectual property rights in it.

    Useful links:
    - [Bulk downloads](https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/)
    - [PUG-REST docs](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest)
    """

    class Meta:
        db_table = "pubchem__compounds"
        verbose_name = "PubChem Compound"

    external_website = "https://pubchem.ncbi.nlm.nih.gov/"
    source_doi = "https://doi.org/10.1093/nar/gkae1059"
    is_redistribution_allowed = True

    # Note: 'id' is set to the PubChem Compound ID (CID).

    substance = table_column.ForeignKey(
        "inventory_management.Substance",
        on_delete=table_column.SET_NULL,
        related_name="pubchem_entries",
        blank=True,
        null=True,
    )
    """
    The registered substance that this entry corresponds to, if any.
    """

    title = table_column.TextField(blank=True, null=True)
    """
    The name that PubChem uses as the title of this compound's page (e.g.
    "Aspirin"). Compounds without a common name use their IUPAC name.
    """

    iupac_name = table_column.TextField(blank=True, null=True)
    """
    The IUPAC name of this compound, as computed by PubChem.
    """

    parent_cid = table_column.IntegerField(blank=True, null=True)
    """
    The CID of this compound's parent, as assigned by PubChem. For example,
    the parent of a salt is its neutralized main component. Most compounds
    are their own parent.

    This is a plain ID rather than a link, as the parent may not be in this
    table. Empty when loaded from the PubChem API.
    """

    synonyms = table_column.JSONField(blank=True, null=True, default=list)
    """
    Other names for this compound, with the best names first. PubChem filters
    out names that are inconsistent with the structure.
    """

    cas_numbers = table_column.JSONField(blank=True, null=True, default=list)
    """
    The CAS Registry Numbers of this compound.

    When loaded from the datastore, these are curated by PubChem. When loaded
    from the PubChem API, these are instead the synonyms that are valid CAS
    numbers, which is less reliable (some are wrong).
    """

    external_ids = table_column.JSONField(blank=True, null=True)
    """
    The IDs of this compound in other databases, as curated by PubChem and
    grouped by database (e.g. `{"ChEMBL ID": ["CHEMBL25"]}`). CAS numbers are
    in `cas_numbers` instead. Empty when loaded from the PubChem API.
    """

    @property
    def external_link(self) -> str:
        """
        URL to this compound in the PubChem website.
        """
        return f"https://pubchem.ncbi.nlm.nih.gov/compound/{self.id}"

    # -------------------------------------------------------------------------

    @classmethod
    def load_source_data(cls):
        raise NotImplementedError(
            "PubChem is too large to load into the database. Build the "
            "datastore instead (`simmate datastores build pubchem.compounds`), "
            "and compounds will be loaded into this table as they are looked up."
        )

    @classmethod
    def load_cids(cls, cids: list[int], force_update: bool = False):
        """
        Copies compounds into this table (if they aren't here already) and
        gives them back.

        Compounds come from the `PubChemCompoundDatastore` if it is built, and
        from the PubChem API otherwise.

        Args:
            cids: The CIDs of the compounds to load.
            force_update: Whether to reload compounds that are already in this
                table (e.g. after the datastore is rebuilt). Their `substance`
                links are kept.

        Returns:
            A queryset of the compounds that were found.
        """
        cids_to_load = cids
        if not force_update:
            existing = set(cls.objects.filter(id__in=cids).values_list("id", flat=True))
            cids_to_load = [cid for cid in cids if cid not in existing]

        if not cids_to_load:
            return cls.objects.filter(id__in=cids)

        if PubChemCompoundDatastore.chunk_files:
            rows = (
                PubChemCompoundDatastore.filter(id__in=cids_to_load)
                .select(
                    "id",
                    "smiles",
                    "inchi_key",
                    "title",
                    "iupac_name",
                    "parent_cid",
                    "synonyms",
                    "cas_numbers",
                    "external_ids",
                )
                .collect()
                .to_dicts()
            )
        else:
            rows = PubChemClient.get_compounds(cids_to_load)

        not_found = set(cids_to_load) - {row["id"] for row in rows}
        if not_found:
            logger.warning(f"CIDs not found in PubChem: {sorted(not_found)}")

        entries = []
        for row in rows:
            # The datastore gives a list of {id_type, value}, which is grouped
            # by id type here. The API gives None.
            external_ids = {}
            for external_id in row["external_ids"] or []:
                external_ids.setdefault(external_id["id_type"], []).append(
                    external_id["value"]
                )

            try:
                molecule_kwargs = cls.from_toolkit(
                    molecule=ToolkitMolecule.from_smiles(row["smiles"]),
                    as_dict=True,
                )
            except Exception:
                # RDKit can't read some of PubChem's SMILES, so PubChem's
                # InChI key is kept to allow exact-match searches
                molecule_kwargs = {"inchi_key": row["inchi_key"]}

            entries.append(
                cls(
                    id=row["id"],
                    molecule_original=row["smiles"],
                    title=row["title"],
                    iupac_name=row["iupac_name"],
                    parent_cid=row["parent_cid"],
                    synonyms=row["synonyms"] or [],
                    cas_numbers=row["cas_numbers"] or [],
                    external_ids=external_ids or None,
                    **molecule_kwargs,
                )
            )

        if force_update:
            cls.objects.bulk_create(
                entries,
                batch_size=1_000,
                update_conflicts=True,
                unique_fields=["id"],
                update_fields=[
                    field.name
                    for field in cls._meta.concrete_fields
                    if field.name not in ("id", "substance", "created_at")
                ],
            )
        else:
            cls.objects.bulk_create(entries, batch_size=1_000, ignore_conflicts=True)

        if settings.postgres_rdkit_extension:
            cls.populate_fingerprint_database(ids=[entry.id for entry in entries])

        return cls.objects.filter(id__in=cids)

    @classmethod
    def search_name(cls, name: str) -> "PubChemCompound | None":
        """
        Finds a compound by its name or CAS number (e.g. "aspirin" or
        "50-78-2") and loads it into this table if needed (see `load_cids`).

        This checks the titles in this table, then the datastore (if built),
        then the PubChem API. When several compounds in the datastore match,
        title matches are preferred, followed by the lowest CID.

        Searching the datastore scans all ~125 million compounds, which can
        take a while.
        """
        name = name.strip()

        match = cls.objects.filter(title__iexact=name).order_by("id").first()
        if match:
            return match

        if PubChemCompoundDatastore.chunk_files:
            name_lower = name.lower()
            is_title = (polars.col("title").str.to_lowercase() == name_lower).fill_null(
                False
            )
            cids = (
                PubChemCompoundDatastore.lf.select(
                    "id", "title", "synonyms", "cas_numbers"
                )
                .filter(
                    is_title
                    | polars.col("synonyms")
                    .list.eval(polars.element().str.to_lowercase())
                    .list.contains(name_lower)
                    | polars.col("cas_numbers").list.contains(name)
                )
                .sort(is_title, "id", descending=[True, False])
                .select("id")
                .collect()["id"]
                .to_list()
            )
        else:
            cids = PubChemClient.get_cids_from_name(name)

        return cls.load_cids(cids[:1]).first() if cids else None

    @classmethod
    def search_molecule(
        cls,
        molecule: ToolkitMolecule | str,
    ) -> "PubChemCompound | None":
        """
        Finds a compound by its structure (an exact InChI key match) and loads
        it into this table if needed (see `load_cids`).

        This checks this table, then the datastore (if built), then the
        PubChem API. When several compounds match, the lowest CID is used.

        Searching the datastore scans all ~125 million compounds, which can
        take a while.
        """
        if not isinstance(molecule, ToolkitMolecule):
            molecule = ToolkitMolecule.from_dynamic(molecule)
        inchi_key = molecule.to_inchi_key()

        match = cls.objects.filter(inchi_key=inchi_key).order_by("id").first()
        if match:
            return match

        if PubChemCompoundDatastore.chunk_files:
            cids = (
                PubChemCompoundDatastore.lf.filter(polars.col("inchi_key") == inchi_key)
                .select("id")
                .sort("id")
                .collect()["id"]
                .to_list()
            )
        else:
            cids = PubChemClient.get_cids_from_inchi_key(inchi_key)

        return cls.load_cids(cids[:1]).first() if cids else None
