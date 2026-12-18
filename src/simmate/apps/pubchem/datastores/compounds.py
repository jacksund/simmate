import shutil

import polars

from simmate.toolkit.datastores import MoleculeDatastore
from simmate.utils import get_directory, logger

from ..client import PubChemClient


class PubChemCompoundDatastore(MoleculeDatastore):
    """
    Datastore with every compound in PubChem (~125 million, as of Dec 2026).

    This is the full catalog. The Postgres `PubChemCompound` table only holds
    "hot" compounds, which are copied over from here when they are looked up
    (see `PubChemCompound.load_cids`).

    Columns from PubChem (see `PubChemClient.extras_files` for the sources):
    `id` (the CID), `smiles` (isomeric), `inchi_key`, `title`, `iupac_name`,
    `parent_cid`, `synonyms` (best names first), `cas_numbers` (curated by
    PubChem), and `external_ids` (a list of `{id_type, value}`, e.g. ChEMBL
    IDs). CAS numbers are not repeated in `external_ids`.

    Disk space needed: ~150 GB in total. The downloaded files are ~13 GB,
    and the datastore is ~10-15 GB before fingerprints (plus ~18 GB for ecfp4
    fingerprints and its index). Each step also writes a new copy to staging,
    and `promote_staging` keeps the previous copy in `old/`.

    To build this, use `simmate datastores build pubchem.compounds`. PubChem has
    no incremental updates here, so add `--restart` to update it. The download
    step only fetches files that have changed. Then refresh the hot compounds in
    Postgres:
        ``` python
        from simmate.database import connect
        from simmate.apps.pubchem.models import PubChemCompound

        PubChemCompound.load_cids(
            list(PubChemCompound.objects.values_list("id", flat=True)),
            force_update=True,
        )
        ```
    """

    app_name = "pubchem"
    datastore_name = "compounds"

    num_chunks = 500
    # NOTE: changing this requires a full rebuild/repartition of the datastore

    build_steps = {
        "download_source_data": {},
        "convert_source_to_parquet": {},
        "remove_invalid_smiles": {},
        "add_chunk_key_column": {},
        "repartition_batched": {"partition_columns": "chunk_key"},
        "add_datastore_id_column": {},
        "add_property_columns": {},
        "add_fingerprints": {"fingerprint_type": "ecfp4_1024_faiss"},
        "build_fingerprint_index": {"fp_type": "ecfp4_1024_faiss"},
    }

    cids_per_source_file: int = 1_000_000
    """
    The range of CIDs in each parquet file that `convert_source_to_parquet`
    writes. CIDs have gaps, so most files have fewer rows than this.
    """

    @classmethod
    def download_source_data(cls):
        """
        Downloads PubChem's bulk files. Only files that changed are downloaded.
        """
        PubChemClient.download_source_data()

    @classmethod
    def convert_source_to_parquet(cls):
        """
        Converts PubChem's bulk files into parquet files in the staging
        directory, with one file for each range of CIDs.

        Run `download_source_data` first. If this is interrupted, rerunning it
        skips the work that was already done.
        """

        # 1. Stream each bulk file into its own parquet. Polars decompresses
        # the gzip files as a stream, so memory stays low even for the large
        # files (e.g. 6.9 GB for InChI keys). These are kept in staging, so that
        # cleaning it removes all progress.
        raw_parquet_directory = get_directory(cls.staging_directory / "raw_parquet")
        for filename, columns in PubChemClient.extras_files.items():
            output_path = raw_parquet_directory / f"{filename.split('.')[0]}.parquet"
            if output_path.exists():
                logger.info(f"Skipping {filename} (already converted)")
                continue

            logger.info(f"Converting {filename}...")
            # Names can contain quote characters, so quoting is turned off.
            # Everything is read as text and IDs are cast after.
            lf = polars.scan_csv(
                PubChemClient.raw_directory / filename,
                separator="\t",
                has_header=False,
                new_columns=columns,
                quote_char=None,
                infer_schema=False,
                encoding="utf8-lossy",
                truncate_ragged_lines=True,
            )
            lf = lf.with_columns(
                polars.col([c for c in columns if c in ("id", "parent_cid")]).cast(
                    polars.Int64
                )
            )
            # full InChIs are large and not needed (Postgres recomputes them
            # with RDKit when compounds are loaded)
            lf = lf.drop("inchi", strict=False)

            # written to a temporary file first, so that an interrupted run
            # doesn't leave a partial file that gets skipped next time
            temp_path = output_path.with_suffix(".tmp")
            lf.sink_parquet(temp_path, compression=cls.compression_mode)
            temp_path.rename(output_path)

        # 2. Join the files for each range of CIDs. The bulk files are sorted
        # by CID, so polars only reads the parts of each file that it needs.
        max_cid = (
            polars.scan_parquet(raw_parquet_directory / "CID-SMILES.parquet")
            .select(polars.col("id").max())
            .collect()
            .item()
        )
        num_files = max_cid // cls.cids_per_source_file + 1
        for file_number in range(num_files):
            output_path = cls.staging_directory / f"{file_number:04d}.parquet"
            if output_path.exists():
                continue

            start = file_number * cls.cids_per_source_file
            in_range = polars.col("id").is_between(
                start,
                start + cls.cids_per_source_file,
                closed="left",
            )
            sources = {
                path.stem: polars.scan_parquet(path).filter(in_range)
                for path in raw_parquet_directory.glob("*.parquet")
            }
            identifiers = sources["CID-Identifiers"]
            df = (
                sources["CID-SMILES"]
                .join(sources["CID-InChI-Key"], on="id", how="left")
                .join(sources["CID-Title"], on="id", how="left")
                .join(sources["CID-IUPAC"], on="id", how="left")
                .join(sources["CID-Parent"], on="id", how="left")
                .join(
                    sources["CID-Synonym-filtered"]
                    .group_by("id")
                    .agg(polars.col("synonym").alias("synonyms")),
                    on="id",
                    how="left",
                )
                .join(
                    identifiers.filter(polars.col("id_type") == "CAS")
                    .group_by("id")
                    .agg(polars.col("value").alias("cas_numbers")),
                    on="id",
                    how="left",
                )
                .join(
                    identifiers.filter(polars.col("id_type") != "CAS")
                    .group_by("id")
                    .agg(polars.struct("id_type", "value").alias("external_ids")),
                    on="id",
                    how="left",
                )
                .sort("id")
                .collect()
            )

            # some ranges have no live CIDs
            if len(df) == 0:
                continue

            cls._write_chunk(df, output_path)
            logger.info(
                f"Converted file {file_number + 1} of {num_files} | Rows: {len(df):,}"
            )

        # 3. The joined files replace these, and the next rebuild should start
        # from fresh copies
        shutil.rmtree(raw_parquet_directory)
        logger.info("Conversion complete!")
