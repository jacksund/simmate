# PubChem

## About

!!! quote

    *PubChem is the world's largest collection of freely accessible chemical information. Search chemicals by name, molecular formula, structure, and other identifiers. Find chemical and physical properties, biological activities, safety and toxicity information, patents, literature citations and more.*

 - [PubChem Website](https://pubchem.ncbi.nlm.nih.gov/)
 - [PubChem Bulk Downloads](https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/)
 - [PubChem API (PUG-REST)](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest)

--------------------------------------------------------------------------------

## About this App

Simmate's `pubchem` app downloads every PubChem compound (~125 million) into a datastore, and copies compounds into the Simmate database as they are looked up.

| Module                 | CLI                      | Workflows                | Data               |
| ---------------------- | ------------------------ | ------------------------ | ------------------ |
| `simmate.apps.pubchem` | :heavy_multiplication_x: | :heavy_multiplication_x: | :heavy_check_mark: |

There are two parts to the data:

- **`PubChemCompoundDatastore`** holds the full catalog as parquet files (see [Datastores](#building-the-datastore) below). It includes each compound's SMILES, InChI key, title, IUPAC name, parent CID, synonyms, CAS numbers, and IDs in other databases (e.g. ChEMBL), plus RDKit properties and fingerprints for similarity searches.
- **`PubChemCompound`** is a database table that only holds "hot" compounds. Compounds are copied into it the first time they are looked up, so they can be viewed in the website and linked to other tables (e.g. substances).

If the datastore is not built, lookups use the PubChem API instead. This works for a few compounds at a time, but the API does not give PubChem's curated CAS numbers or external IDs.

--------------------------------------------------------------------------------

## Installation

1. Add `pubchem` to the list of installed Simmate apps with:
``` bash
simmate config add pubchem
```

2. Ensure everything is configured correctly:
``` shell
simmate config test pubchem
```

3. Add new tables to your database:
``` shell
simmate database update
```

4. (Optional) Build the datastore, as described below.

--------------------------------------------------------------------------------

## Building the datastore

PubChem is too large to load into the database, so `simmate database load pubchem` is not supported. Instead, the datastore is built from PubChem's bulk files. These are the "Extras" files on [PubChem's FTP site](https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/Extras/), which list one column per file (e.g. `CID-SMILES.gz`) for all compounds:

| File                      | Size  | Columns                          |
| ------------------------- | ----- | -------------------------------- |
| `CID-SMILES.gz`           | 1.4G  | `smiles`                         |
| `CID-InChI-Key.gz`        | 6.9G  | `inchi_key`                      |
| `CID-Title.gz`            | 1.7G  | `title`                          |
| `CID-IUPAC.gz`            | 1.7G  | `iupac_name`                     |
| `CID-Parent.gz`           | 522M  | `parent_cid`                     |
| `CID-Synonym-filtered.gz` | 1.0G  | `synonyms`                       |
| `CID-Identifiers.tsv.gz`  | 93M   | `cas_numbers` and `external_ids` |

Plan for ~150 GB of free disk space. The downloads are ~13 GB, and the datastore is ~10-15 GB before fingerprints (plus ~18 GB for ecfp4 fingerprints and its similarity index). Each step also writes a new copy of the datastore, and the previous copy is kept until the next step finishes.

To download the files and run every step:

``` bash
simmate datastores build pubchem.compounds
```

If this is interrupted, run the same command again to continue from where it stopped. You can check on it at any time with:

``` bash
simmate datastores stats pubchem.compounds
```

Once it finishes, you can free up some disk space by deleting the previous copy:

``` bash
simmate datastores clean pubchem.compounds --old
```

See [our datastores guide](../full_guides/database/datastores.md) for more commands, such as running one step at a time.

### Updating

PubChem changes a few thousand compounds each week. To update, build the datastore again from the start. Only files that changed are downloaded (by checking their md5 checksums).

``` bash
simmate datastores build pubchem.compounds --restart
```

!!! warning
    The live datastore is replaced as each step finishes, so lookups and similarity searches may not work until the build is done.

Afterwards, refresh the compounds that are already in the database:

``` python
from simmate.database import connect
from simmate.apps.pubchem.models import PubChemCompound

PubChemCompound.load_cids(
    list(PubChemCompound.objects.values_list("id", flat=True)),
    force_update=True,
)
```

--------------------------------------------------------------------------------

## Datasets

| Dataset   | Disk Space | Rows (#)            | SQL Table            | Python Class      |
| --------- | ---------- | ------------------- | -------------------- | ----------------- |
| Compounds | ---        | only looked-up CIDs | `pubchem__compounds` | `PubChemCompound` |

!!! tip
    Read through [our database guide](../full_guides/database/basic_use.md) to learn how to work with these datasets

!!! example

    === "python"
        ``` python
        from simmate.database import connect
        from simmate.apps.pubchem.models import PubChemCompound
        from simmate.apps.pubchem.datastores import PubChemCompoundDatastore

        # load compounds into the database (by CID, name, CAS number, or structure)
        compounds = PubChemCompound.load_cids([2244, 3672])
        aspirin = PubChemCompound.search_name("aspirin")
        aspirin = PubChemCompound.search_name("50-78-2")
        aspirin = PubChemCompound.search_molecule("CC(=O)Oc1ccccc1C(=O)O")

        # query the full catalog directly
        df = PubChemCompoundDatastore.filter(id__in=[2244, 3672]).collect()
        similar = PubChemCompoundDatastore.filter_to_mdf(
            similarity="CC(=O)Oc1ccccc1C(=O)O",
            similarity_count=50,
            similarity_type="ecfp4_1024_faiss",
        )
        ```

!!! note
    Name and structure searches scan the full datastore when a compound is not in the database yet, which can take a while.

--------------------------------------------------------------------------------
