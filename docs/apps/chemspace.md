# ChemSpace

## About

!!! quote

    *Encompassing REAL and Freedom Spaces, [ChemSpace] boasts over 50 billion accessible molecules. It serves as an ideal platform for efficient hit finding and exploration – from uncovering previously unknown starting points for your discovery projects to rapid hit expansion and optimization using cutting-edge technologies in Computational Chemistry, Bioinformatics, and Machine Learning.*

 - [ChemSpace Website](https://chem-space.com/)
 - [ChemSpace Web Search](https://chem-space.com/search)
 - [ChemSpace Downloads](https://chem-space.com/compounds)

--------------------------------------------------------------------------------

## About this App

Simmate's `chemspace` app helps to download ChemSpace data & load it into the Simmate database.

| Module                   | CLI                      | Workflows                | Data               |
| ------------------------ | ------------------------ | ------------------------ | ------------------ |
| `simmate.apps.chemspace` | :heavy_multiplication_x: | :heavy_multiplication_x: | :heavy_check_mark: |

--------------------------------------------------------------------------------

## Installation

1. Add `chemspace` to the list of installed Simmate apps with:
``` bash
simmate config add chemspace
```

2. Ensure everything is configured correctly:
``` shell
simmate config test chemspace
```

3. Add new tables to your database:
``` shell
simmate database update
```

4. (Optional) Build the datastore, as described below.

--------------------------------------------------------------------------------

## Building the datastore

ChemSpace's Freedom Space is too large to load into the database, so `simmate database load chemspace` is not supported. Instead, it is built into a datastore (`chemspace.freedom_4`).

1. Add the S3 credentials that ChemSpace gave you to your settings:
``` yaml
chemspace:
  s3:
    url: https://example.com
    access_key: example-key
    secret_key: example-secret
    buckets:
      example-bucket: example/prefix
```

2. Download the source files (to `~/simmate/chemspace/raw/`) and run every step:
``` shell
simmate datastores build chemspace.freedom_4
```

If the build is interrupted, run the same command again to continue from where it stopped. See [our datastores guide](../full_guides/database/datastores.md) for more commands.

--------------------------------------------------------------------------------

## Datasets

| Dataset           | Disk Space | Rows (#) | SQL Table                             | Python Class                    |
| ----------------- | ---------- | -------- | ------------------------------------- | ------------------------------- |
| Freedom Molecules | ---        | ---      | `chemspace__freedom_space__molecules` | `ChemSpaceFreedomSpaceMolecule` |

!!! tip
    Read through [our database guide](../full_guides/database/basic_use.md) to learn how to work with these datasets

!!! example

    === "python"
        ``` python
        from simmate.database import connect
        from simmate.apps.chemspace.models import ChemSpaceFreedomSpaceMolecule

        mol_sample_data = ChemSpaceFreedomSpaceMolecule.objects.to_dataframe(limit=5_000)
        ```

--------------------------------------------------------------------------------
