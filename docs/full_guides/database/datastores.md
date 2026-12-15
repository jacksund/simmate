# Datastores

## About

Some datasets are too large for database tables, such as the ~125 million compounds in PubChem. Simmate stores these as *datastores*, which are folders of [parquet](https://parquet.apache.org/) files that are searched with [polars](https://pola.rs/).

Each datastore has a name with the format `<app>.<datastore>`, such as `pubchem.compounds`. Its files are in `~/simmate/<app>/datastores/<datastore>/`, which has up to three copies:

| Copy      | Description                                                      |
| --------- | ---------------------------------------------------------------- |
| `live`    | The copy that is used by searches, the website, and Python       |
| `staging` | The output of the latest build step, before it is made live      |
| `old`     | The previous live copy, in case you need to go back to it        |

--------------------------------------------------------------------------------

## Commands

| Command                                   | Use                                                         |
| ----------------------------------------- | ----------------------------------------------------------- |
| `simmate datastores list`                 | Shows all datastores and their build progress               |
| `simmate datastores stats <name>`         | Shows the rows, size, and columns of each copy              |
| `simmate datastores build <name>`         | Runs all build steps                                        |
| `simmate datastores run-step <name> <step>` | Runs one build step and leaves the output in staging |
| `simmate datastores preview <name>`       | Shows a few rows (add `--source staging` to check a step)   |
| `simmate datastores promote <name>`       | Makes the staging copy live                                 |
| `simmate datastores rollback <name>`      | Swaps the live and old copies                               |
| `simmate datastores clean <name>`         | Deletes the `--staging` and/or `--old` copies               |

--------------------------------------------------------------------------------

## Building a datastore

Run every step with one command:

``` bash
simmate datastores build pubchem.compounds
```

If a build is interrupted, run the same command again. It continues from where it stopped, including partway through a step. To start over with new source data, add `--restart`.

You can also run a single step, and check its output before making it live:

``` bash
simmate datastores run-step pubchem.compounds add_property_columns
simmate datastores preview pubchem.compounds --source staging
simmate datastores promote pubchem.compounds
```

!!! note
    Progress is only tracked for steps that are run with `build` or `run-step`. If you ran some steps in Python, use `--start-at` to say which step is next:
    ``` bash
    simmate datastores build pubchem.compounds --start-at add_property_columns
    ```

--------------------------------------------------------------------------------

## Adding your own datastore

1. Make a `Datastore` class in your app's `datastores` module. Use `build_steps` to list the methods that build it (in order), along with their inputs:

``` python
# in my_app/datastores/molecules.py

from simmate.toolkit.datastores import MoleculeDatastore


class ExampleDatastore(MoleculeDatastore):

    app_name = "my_app"
    datastore_name = "molecules"

    num_chunks = 100

    build_steps = {
        "convert_source_to_parquet": {},
        "remove_invalid_smiles": {},
        "add_chunk_key_column": {},
        "repartition_batched": {"partition_columns": "chunk_key"},
        "add_datastore_id_column": {},
        "add_property_columns": {},
        "add_fingerprints": {"fingerprint_type": "ecfp4"},
        "build_fingerprint_index": {"fp_type": "ecfp4"},
    }

    @classmethod
    def convert_source_to_parquet(cls):
        # write parquet file(s) with `id` and `smiles` columns
        # to `cls.staging_directory`
        ...
```

2. Import the class in `my_app/datastores/__init__.py`:

``` python
from .molecules import ExampleDatastore
```

3. Check that it is listed, and then build it:

``` bash
simmate datastores list
simmate datastores build my_app.molecules
```

--------------------------------------------------------------------------------
