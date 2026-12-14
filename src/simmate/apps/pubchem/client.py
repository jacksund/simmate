import hashlib
import time

import requests

from simmate.config import settings
from simmate.toolkit import Molecule
from simmate.utils import chunk_list, download_file, get_directory, logger


class PubChemClient:
    """
    A client for downloading compound data from
    [PubChem](https://pubchem.ncbi.nlm.nih.gov/).

    Data comes from two places:

    - Bulk files for *all* compounds (~125 million), from the "Extras" folder
      of PubChem's FTP site. These are used to build the
      `PubChemCompoundDatastore`.
    - The PUG-REST API, for a few compounds at a time. This is used when the
      datastore is not built.

    Useful links:
    - [Bulk downloads](https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/)
    - [Bulk file descriptions](https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/Extras/README-Extras)
    - [PUG-REST docs](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest)
    """

    # DEV-NOTE:
    # You can do a lot of this with PubChemPy, but that package hasn't been updated
    # since 2016, and it's pretty outdated. We just implement our version
    # here that uses requests instead of urlopen

    PUBCHEM_URL_BASE = "https://pubchem.ncbi.nlm.nih.gov/rest"

    EXTRAS_URL = "https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/Extras/"

    raw_directory = settings.config_directory / "pubchem" / "raw"
    """
    Where the bulk files are downloaded to.
    """

    extras_files: dict[str, list[str]] = {
        "CID-SMILES.gz": ["id", "smiles"],
        "CID-InChI-Key.gz": ["id", "inchi", "inchi_key"],
        "CID-Title.gz": ["id", "title"],
        "CID-IUPAC.gz": ["id", "iupac_name"],
        "CID-Parent.gz": ["id", "parent_cid"],
        "CID-Synonym-filtered.gz": ["id", "synonym"],
        "CID-Identifiers.tsv.gz": ["id", "value", "id_type"],
    }
    """
    The bulk files that are used, mapped to their column names. All are
    tab-separated with no header row, and are sorted by CID. Synonyms and
    identifiers have one row per value, so a CID can have many rows.

    PubChem regenerates these files with every dump, so they always match the
    current state of the database.
    """

    # -------------------------------------------------------------------------

    @classmethod
    def download_source_data(cls):
        """
        Downloads PubChem's bulk files (~13 GB) to `raw_directory`.

        Files that already match the md5 checksum published by PubChem are
        skipped. So rerunning this both resumes a failed download and picks up
        PubChem's latest dump.
        """
        get_directory(cls.raw_directory)

        for filename in cls.extras_files:
            url = cls.EXTRAS_URL + filename
            local_path = cls.raw_directory / filename

            # checksum files are formatted as "<md5>  <filename>"
            response = requests.get(url + ".md5")
            response.raise_for_status()
            expected_md5 = response.text.split()[0]

            if local_path.exists():
                with local_path.open("rb") as file:
                    if hashlib.file_digest(file, "md5").hexdigest() == expected_md5:
                        logger.info(f"Skipping {filename} (already up to date)")
                        continue

            logger.info(f"Downloading {filename}...")
            download_file(url, local_path)

            with local_path.open("rb") as file:
                if hashlib.file_digest(file, "md5").hexdigest() != expected_md5:
                    raise ValueError(
                        f"The download of {filename} failed its checksum. "
                        "Rerun this method to download it again."
                    )

        logger.info("PubChem data ready.")

    # -------------------------------------------------------------------------

    @classmethod
    def get_compounds(cls, cids: list[int]) -> list[dict]:
        """
        Gives data for each CID from the PUG-REST API, using the same columns
        as `PubChemCompoundDatastore`. CIDs that are not found are left out.

        The API does not give PubChem's curated CAS numbers, external IDs, or
        parent CIDs. Instead, `cas_numbers` lists the synonyms that are valid
        CAS numbers, which is less reliable than the curated list (PubChem
        often has several CAS numbers in its synonyms, and some are wrong).
        `external_ids` and `parent_cid` are None.
        """
        from simmate.apps.cas_registry.utils import validate_cas_number

        compounds = []
        for batch in chunk_list(cids, 1_000):
            data = {"cid": ",".join(str(cid) for cid in batch)}
            properties = cls._post(
                "compound/cid/property/SMILES,InChIKey,Title,IUPACName/JSON",
                data,
            )
            if not properties:
                continue
            synonyms = cls._post("compound/cid/synonyms/JSON", data)
            synonyms_by_cid = (
                {
                    entry["CID"]: entry.get("Synonym", [])
                    for entry in synonyms["InformationList"]["Information"]
                }
                if synonyms
                else {}
            )

            for entry in properties["PropertyTable"]["Properties"]:
                names = synonyms_by_cid.get(entry["CID"], [])
                compounds.append(
                    dict(
                        id=entry["CID"],
                        smiles=entry.get("SMILES"),
                        inchi_key=entry.get("InChIKey"),
                        title=entry.get("Title"),
                        iupac_name=entry.get("IUPACName"),
                        parent_cid=None,
                        synonyms=names,
                        cas_numbers=[n for n in names if validate_cas_number(n)],
                        external_ids=None,
                    )
                )
        return compounds

    @classmethod
    def get_cids_from_name(cls, name: str) -> list[int]:
        """
        Gives the CIDs that match a name (e.g. "aspirin") or a CAS number,
        using the PUG-REST API. These are in PubChem's order of relevance.
        """
        response = cls._post("compound/name/cids/JSON", {"name": name})
        return response["IdentifierList"]["CID"] if response else []

    @classmethod
    def get_cids_from_inchi_key(cls, inchi_key: str) -> list[int]:
        """
        Gives the CIDs that match an InChIKey, using the PUG-REST API.
        """
        response = cls._post("compound/inchikey/cids/JSON", {"inchikey": inchi_key})
        return response["IdentifierList"]["CID"] if response else []

    @classmethod
    def _post(cls, endpoint: str, data: dict) -> dict | None:
        """
        Sends a POST request to the PUG-REST API and gives the JSON response,
        or None if nothing was found (PubChem responds with a 404).

        Requests are spaced out to stay under PubChem's limit of 5 per second.
        """
        time.sleep(0.2)
        response = requests.post(f"{cls.PUBCHEM_URL_BASE}/pug/{endpoint}", data=data)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    # -------------------------------------------------------------------------

    # TODO: These methods are to parset the *full* PubChem webpage when we
    # want to pull even more data.

    @classmethod
    def _get_pubchem_data(cls, cid: str):
        raise NotImplementedError()

        # Step 2: call the API endpoint using the CID, which gives us much
        # more data to work with
        cid_api_url = cls.PUBCHEM_URL_BASE + f"/pug_view/data/compound/{cid}/JSON/"
        cid_response = requests.get(cid_api_url)
        cid_data = cid_response.json()

        cid_data_cleaned = cls._parse_pubchem_response(cid_data)

        return cid_data_cleaned

    @classmethod
    def _parse_pubchem_response(cls, cid_data: dict) -> dict:
        """
        Takes the full page response and parses out + flattens data into the
        format used by the Simmate table
        """

        records = cid_data["Record"]

        cleaned_data = {
            "pubchem_id": records["RecordNumber"],
            "common_name": records["RecordTitle"],
        }

        smiles = cls._get_smiles(records)
        cleaned_data["molecule"] = Molecule.from_smiles(smiles)
        cleaned_data["molecule_original"] = smiles

        # TODO: add other properties that need more cleaning. Might use LLM
        # physcial_state = cls._get_physical_state(records)

        return cleaned_data

    @classmethod
    def _get_nested_section(cls, section: dict, heading_path: list[str]):

        if not heading_path:  # empty path ends recursion
            return section

        next_heading = heading_path[0]
        for subsection in section["Section"]:
            if next_heading == subsection["TOCHeading"]:
                return cls._get_nested_section(subsection, heading_path[1:])

    @classmethod
    def _get_smiles(cls, records):
        return cls._get_nested_section(
            records,
            [
                "Names and Identifiers",
                "Computed Descriptors",
                "Canonical SMILES",
            ],
        )["Information"][0]["Value"]["StringWithMarkup"][0]["String"]

    @classmethod
    def _get_physical_state(cls, records):
        raise NotImplementedError()
        # OPTIMIZE: it might be more efficient to pass ALL metadata and ask it
        # to determine ALL properties in a single prompt + API call. But also
        # this might lead to more errors...
        # section = cls._get_nested_section(
        #     records,
        #     [
        #         "Chemical and Physical Properties",
        #         "Experimental Properties",
        #         "Physical Description",  # or "Color / Form"?
        #     ],
        # )
        # prompt = (
        #     "Given the following information, is this compound a solid, liquid, "
        #     f"or gas? Make your answer a single word. \n\n {section}"
        # )
        # Then call the llm to get an answer
