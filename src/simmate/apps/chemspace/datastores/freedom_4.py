import bz2
from pathlib import Path

import polars

from simmate.toolkit.datastores import MoleculeDatastore
from simmate.utils import dispatch, get_hash_key, logger

from ..client import ChemspaceClient


class ChemspaceFreedom4(MoleculeDatastore):
    """
    Datastore for processing ChemSpace Freedom 4 source data into parquets,
    building search indexes, etc.

    The full dataset is ~90 billion molecules.

    To build this, use `simmate datastores build chemspace.freedom_4`.
    """

    app_name = "chemspace"
    datastore_name = "freedom_4"

    num_chunks = 20_000

    build_steps = {
        "download_source_data": {},
        "convert_source_to_parquet": {},
        # ChemSpace's own properties are used in place of the RDKit ones, because
        # computing those for every molecule would take too long
        "rename_columns": {
            "mapping": {
                "ID": "id",
                "SMILES": "smiles",
                "MW": "molecular_weight_exact",
                "LogP": "log_p_rdkit",
                "HBA": "num_h_acceptors",
                "HBD": "num_h_donors",
            }
        },
        "add_rule_of_5_column": {},
        "add_chunk_key_column": {},
        "repartition_batched": {"partition_columns": "chunk_key"},
        "add_datastore_id_column": {},
        "add_fingerprints": {"fingerprint_type": "ecfp4_1024_faiss"},
        "build_fingerprint_index": {"fp_type": "ecfp4_1024_faiss"},
    }

    @classmethod
    def download_source_data(cls):
        """
        Downloads ChemSpace's source files. Files that were already downloaded
        are skipped.
        """
        ChemspaceClient.download_source_data()

    @classmethod
    def convert_source_to_parquet(cls, parallel_job: bool = False):
        """
        Converts each .bz2 source file to a parquet file in the staging
        directory (1:1). Run `download_source_data` first.
        """
        source_dir = ChemspaceClient.raw_directory
        all_files = [p for p in source_dir.rglob("*.bz2") if p.is_file()]
        if not all_files:
            raise FileNotFoundError(
                f"No ChemSpace source files (.bz2) were found in {source_dir}. "
                "Run `download_source_data` first, and make sure that "
                "`chemspace.s3` is set in your simmate settings."
            )
        processed_hashes = {p.stem for p in cls.staging_directory.glob("*.parquet")}
        files_to_process = [
            f for f in all_files if get_hash_key(str(f)) not in processed_hashes
        ]
        logger.info(
            f"Found {len(all_files)} source files; "
            f"{len(processed_hashes)} already converted, "
            f"{len(files_to_process)} to process"
        )

        dispatch(
            files_to_process,
            cls._convert_single_source,
            parallel="job" if parallel_job else "single",
        )
        logger.info("Conversion complete!")

    @classmethod
    def _convert_single_source(cls, file_path: str | Path):
        file_path = Path(file_path)
        output_path = cls.staging_directory / f"{get_hash_key(str(file_path))}.parquet"
        if output_path.exists():
            logger.info(f"Skipping {file_path.name} - already converted.")
            return

        with bz2.open(file_path, "rb") as f_in:
            df = polars.read_csv(
                f_in.read(),
                separator="\t",
                infer_schema_length=None,
            )

        # BUG-FIX: Their first file has many header rows scattered through
        if "H19_1_PART" in file_path.name:
            float_cols = ["MW", "LogP", "FSP3", "TPSA"]
            int_cols = ["Components", "HAC", "HBA", "HBD", "RotBonds", "reaction_id"]
            df = df.filter(polars.col("SMILES") != "SMILES").with_columns(
                [polars.col(c).cast(polars.Float64) for c in float_cols]
                + [polars.col(c).cast(polars.Int64) for c in int_cols]
            )

        cls._write_chunk(df, output_path)
        logger.info(f"Converted {file_path.name} | Rows: {len(df):,}")
