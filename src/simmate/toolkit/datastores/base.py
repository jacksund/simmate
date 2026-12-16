import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import polars
import pyarrow.parquet
import yaml
from django.utils.functional import classproperty
from rich.filesize import decimal as format_size

from simmate.config import settings
from simmate.utils import (
    chunk_list,
    dispatch,
    filter_polars_df,
    get_chunk_key,
    get_directory,
    logger,
)

from .utils import update_column


class Datastore:
    """
    Base class for datasets containing millions of rows where memory, parsing,
    and fast search times are an issue.
    """

    app_name: str = None
    """
    The name of the app that this datastore belongs to. This is used to
    organize datastores into subdirectories of the simmate base directory
    (e.g. ~/simmate/chembl/datastores/)
    """

    datastore_name: str = None
    """
    The name of the datastore. This is used to organize datastores into
    subdirectories of the simmate base directory 
    (e.g. ~/simmate/chembl/datastores/molecules)

    Use the `directory` property for the more robust Path object
    """

    num_chunks: int = 1
    """
    Number of chunks used when hashing string IDs to chunk_keys.
    
    Chunks is set to 1 (disabled) by default
    """

    datastore_id_multiplier: int = 1_000_000_000
    """
    Multiplier used to offset the row index by chunk_key when generating datastore_id.
    """

    compression_mode: str = "zstd"  # or "lz4"
    # comparison of file with 5mil rows + SMILES:
    #
    # zstd: 108mb
    # %timeit df = polars.read_parquet("test-zstd.parquet")
    # 394 ms ± 20.4 ms per loop (mean ± std. dev. of 7 runs, 1 loop each)
    #
    # lz4: 217mb
    # %timeit df = polars.read_parquet("test-zstd.parquet")
    # 229 ms ± 15.9 ms per loop (mean ± std. dev. of 7 runs, 1 loop each)
    #
    # so... you decide between 2x disk or 2x read speed

    build_steps: dict[str, dict] = {}
    """
    The steps to build this datastore, in order. Each is the name of a method
    and the kwargs to call it with. Use `build` to run all of them, or
    `run_step` to run just one.
    """

    # -------------------------------------------------------------------------

    # file/dir names

    @classproperty
    def name_full(cls) -> str:
        """
        The app and datastore name together (e.g. "pubchem.compounds"), which
        is how datastores are named in the `simmate datastores` commands.
        """
        if cls.app_name:
            return f"{cls.app_name}.{cls.datastore_name}"
        return cls.datastore_name

    @classproperty
    def base_directory(cls) -> Path:
        """
        Path object of the directory where all datastore components (live, staging, old) are stored.
        """
        if cls.app_name:
            path = (
                settings.config_directory
                / cls.app_name
                / "datastores"
                / cls.datastore_name
            )
        else:
            path = settings.config_directory / "datastores" / cls.datastore_name

        # not created here, so that checking on a datastore doesn't make folders
        return path.absolute()

    @classproperty
    def directory(cls) -> Path:
        """
        Alias for base_directory for backwards compatibility.
        """
        return cls.base_directory

    @classproperty
    def live_directory(cls) -> Path:
        """Directory for active parquet chunk files."""
        return cls.base_directory / "live"

    @classproperty
    def staging_directory(cls) -> Path:
        """Directory for staging new/updated parquet chunk files."""
        return get_directory(cls.base_directory / "staging")

    @classproperty
    def old_directory(cls) -> Path:
        """Directory for backing up previous live parquet chunk files."""
        return cls.base_directory / "old"

    @classproperty
    def chunk_files(cls) -> list[Path]:
        """
        Returns a sorted list of existing parquet chunk files in the live directory.
        """
        return cls.get_files("live")

    @classproperty
    def chunk_files_wildcard(cls) -> Path:
        """
        Wildcard path object for the live directory + all parquet files in it.
        """
        return cls.live_directory / "**" / "*.parquet"

    @classmethod
    def get_files(cls, source: str = "live") -> list[Path]:
        """
        Returns a sorted list of the parquet files in the live, staging, or old
        directory. This is empty if the directory doesn't exist.
        """
        if source not in ("live", "staging", "old"):
            raise ValueError(f"Unknown source: {source}. Use live, staging, or old.")
        files = [
            f for f in (cls.base_directory / source).rglob("*.parquet") if f.is_file()
        ]
        # the full path breaks ties, as partitioned files all have the same name
        return sorted(files, key=lambda f: (f.name, f))

    @classmethod
    def has_files(cls, source: str = "live") -> bool:
        """
        Whether the live, staging, or old directory has any parquet files. This
        stops at the first one, as listing millions of files is slow.
        """
        return any((cls.base_directory / source).rglob("*.parquet"))

    # -------------------------------------------------------------------------

    # BUILDING

    # Each step in `build_steps` reads from live and writes to staging, which
    # is then promoted to live. To keep track of progress, each directory has a
    # history file that lists the steps that made it (like the migrations table
    # of a database). Staging starts with the history of live and adds its own
    # step. The file moves with the directory when it is promoted.

    @classmethod
    def build(cls, start_at: str = None, restart: bool = False):
        """
        Runs all `build_steps` that are missing from the history, and promotes
        staging after each one.

        If an earlier build was interrupted, this continues from where it
        stopped.

        Args:
            start_at: The step to start from, which runs it and all steps after
                it. Use this to redo steps, or when progress is unknown because
                steps were run without `run_step`.
            restart: Whether to start over from the first step, such as when
                there is new source data. This deletes anything in staging, and
                live is replaced as each step finishes.
        """
        steps = list(cls.build_steps)
        if not steps:
            raise NotImplementedError(f"{cls.name_full} has no `build_steps` set.")
        if start_at and restart:
            raise ValueError("Only one of `start_at` or `restart` can be given.")
        if start_at and start_at not in steps:
            raise ValueError(f"Unknown step: {start_at}. Use one of {steps}.")

        if start_at:
            steps_to_run = steps[steps.index(start_at) :]
        elif restart:
            cls.clean(staging=True)
            steps_to_run = steps
        else:
            # the last step may have finished without being promoted
            history = cls.get_history("staging")
            if history and history[-1]["finished_at"]:
                cls.promote_staging()

            # if a step was interrupted, staging has the latest history
            history = cls.get_history("staging") or cls.get_history("live")
            if not history and (cls.has_files("live") or cls.has_files("staging")):
                raise RuntimeError(
                    f"{cls.name_full} has files, but it is unknown which steps made "
                    "them. Set `start_at` to the next step to run, or use `restart` "
                    f"to start over. The steps are {steps}."
                )

            # the interrupted step goes first, as its files are still in staging
            past_steps = [entry["step"] for entry in history]
            steps_to_run = [
                entry["step"]
                for entry in history
                if not entry["finished_at"] and entry["step"] in steps
            ] + [step for step in steps if step not in past_steps]

        if not steps_to_run:
            logger.info(
                f"{cls.name_full} is already built. Use `restart` to build it again."
            )
            return

        for number, step in enumerate(steps_to_run, start=1):
            logger.info(f"Step {number} of {len(steps_to_run)}: {step}")
            cls.run_step(step)
            # some steps have nothing to promote (e.g. downloads and indexes)
            if cls.has_files("staging"):
                cls.promote_staging()

        logger.info(f"Finished building {cls.name_full}!")

    @classmethod
    def run_step(cls, step: str):
        """
        Runs one of the `build_steps`, leaving its results in staging. Call
        `promote_staging` afterwards to use them.

        If this step was interrupted earlier, then it continues from there. If
        it already finished earlier, then it and all steps after it are removed
        from the history, so that `build` redoes the later steps as well.
        """
        if step not in cls.build_steps:
            raise ValueError(
                f"Unknown step: {step}. Use one of {list(cls.build_steps)}."
            )

        history = cls.get_history("staging")
        if not history or history[-1]["step"] != step:
            # Steps skip any files that are already in staging, so files from
            # another step would make this one skip work without any error
            if cls.has_files("staging"):
                staging_step = history[-1]["step"] if history else "an unknown step"
                raise RuntimeError(
                    f"Can't run {step}, because staging has files from "
                    f"{staging_step}. Promote or clean staging first."
                )

            steps = list(cls.build_steps)
            earlier_steps = steps[: steps.index(step)]
            history = cls.get_history("live")
            if not history and cls.has_files("live"):
                # Live was made without `run_step`. This step uses those files, so
                # the steps before it must be done, but nothing else is known.
                history = [
                    dict(
                        step=earlier_step,
                        kwargs=cls.build_steps[earlier_step],
                        started_at="unknown",
                        finished_at="unknown",
                    )
                    for earlier_step in earlier_steps
                ]

            # when running a step again, the steps after it need to be redone. A new
            # step can be anywhere in `build_steps`, so it keeps the later ones.
            if step in [entry["step"] for entry in history]:
                history = [e for e in history if e["step"] in earlier_steps]
            history.append(
                dict(
                    step=step,
                    kwargs=cls.build_steps[step],
                    started_at=datetime.now().astimezone().replace(microsecond=0),
                    finished_at=None,
                )
            )
            cls._write_history("staging", history)
        elif history[-1]["finished_at"]:
            logger.info(f"{step} already finished and is waiting to be promoted.")
            return

        getattr(cls, step)(**cls.build_steps[step])

        history[-1]["finished_at"] = datetime.now().astimezone().replace(microsecond=0)
        if cls.has_files("staging"):
            cls._write_history("staging", history)
            return

        # The step didn't write any files (e.g. downloads and indexes), so there
        # is nothing to promote. The files in live are still the same, so this
        # only updates the step in its history and keeps the steps after it.
        (cls.staging_directory / cls.history_name).unlink()
        live_history = cls.get_history("live") or history[:-1]
        if not live_history and cls.has_files("live"):
            return  # it is still unknown which steps made live
        past_steps = [entry["step"] for entry in live_history]
        if step in past_steps:
            live_history[past_steps.index(step)] = history[-1]
        else:
            live_history.append(history[-1])
        cls._write_history("live", live_history)

    history_name: str = "history.yaml"
    """
    The name of the file that lists the steps that made a directory.
    """

    @classmethod
    def get_history(cls, source: str = "live") -> list[dict]:
        """
        The steps that made the live, staging, or old directory, in the order
        that they were run. This is empty if the steps are unknown.

        Each has a `step`, `kwargs`, `started_at`, and `finished_at`. The last
        one has no `finished_at` if it is still running or was interrupted.
        """
        history_file = cls.base_directory / source / cls.history_name
        if not history_file.exists():
            return []
        return yaml.safe_load(history_file.read_text()) or []

    @classmethod
    def _write_history(cls, source: str, history: list[dict]):
        history_file = cls.base_directory / source / cls.history_name
        history_file.parent.mkdir(parents=True, exist_ok=True)
        history_file.write_text(yaml.safe_dump(history, sort_keys=False))

    # -------------------------------------------------------------------------

    @classmethod
    def promote_staging(cls):
        """
        Promotes the staging directory to live, moving the current live
        directory to old.
        """
        if not cls.has_files("staging"):
            logger.warning("Staging directory is empty. Nothing to promote.")
            return

        history = cls.get_history("staging")
        if history and not history[-1]["finished_at"]:
            raise RuntimeError(
                f"Can't promote staging, because {history[-1]['step']} was "
                "interrupted. Run that step again to finish it."
            )

        # 1. Remove old_directory if it exists
        cls.clean(old=True)

        # 2. Rename live to old
        if cls.live_directory.exists():
            cls.live_directory.rename(cls.old_directory)

        # 3. Rename staging to live
        if cls.staging_directory.exists():
            cls.staging_directory.rename(cls.live_directory)

    @classmethod
    def rollback(cls):
        """
        Swaps the old and live directories, which undoes the last promotion.
        Running this a second time swaps them back.
        """
        if not cls.has_files("old"):
            logger.warning("Old directory is empty. Nothing to roll back to.")
            return

        # staging was made from the current live files, so its remaining files
        # can't be made from the old ones
        if cls.has_files("staging"):
            raise RuntimeError(
                "Can't roll back while staging has files. Clean staging first."
            )

        swap_directory = cls.base_directory / "swap"
        cls.live_directory.rename(swap_directory)
        cls.old_directory.rename(cls.live_directory)
        swap_directory.rename(cls.old_directory)

    @classmethod
    def clean(cls, staging: bool = False, old: bool = False):
        """
        Deletes the staging and/or old directories. Live is never deleted.
        """
        if staging and (cls.base_directory / "staging").exists():
            shutil.rmtree(cls.base_directory / "staging")
        if old and cls.old_directory.exists():
            shutil.rmtree(cls.old_directory)

    # -------------------------------------------------------------------------

    @classmethod
    def get_stats(cls, source: str = "live") -> dict:
        """
        Gives the last build step, files, rows, size, and columns of the live,
        staging, or old directory. Only the footer of each file is read.
        """
        files = cls.get_files(source)
        history = cls.get_history(source)
        if not history:
            progress = "unknown steps" if files else "empty"
        else:
            past_steps = [entry["step"] for entry in history]
            num_done = sum(step in past_steps for step in cls.build_steps)
            progress = f"{num_done} of {len(cls.build_steps)}"
            if not history[-1]["finished_at"]:
                progress += " (unfinished)"

        return dict(
            step=history[-1]["step"] if history else None,
            progress=progress,
            num_files=len(files),
            num_rows=sum(pyarrow.parquet.read_metadata(f).num_rows for f in files),
            size=format_size(sum(f.stat().st_size for f in files)),
            columns=polars.read_parquet_schema(files[0]).names() if files else [],
        )

    @classmethod
    def show_stats(cls):
        """
        Prints the stats of each directory, the similarity search indexes, and
        the build steps.
        """
        print(f"{cls.name_full} ({cls.base_directory})\n")

        for source in ("live", "staging", "old"):
            stats = cls.get_stats(source)
            print(f"{source.upper()}: {stats['progress']}")
            if not stats["num_files"]:
                continue
            print(f"    step:    {stats['step'] or 'unknown'}")
            print(f"    files:   {stats['num_files']:,}")
            print(f"    rows:    {stats['num_rows']:,}")
            print(f"    size:    {stats['size']}")
            print(f"    columns: {', '.join(stats['columns'])}")

        vectors_directory = cls.base_directory / "vectors"
        index_files = [f for f in vectors_directory.glob("*") if f.is_file()]
        if index_files:
            size = format_size(sum(f.stat().st_size for f in index_files))
            print(f"INDEXES: {len(index_files):,} files ({size})")

        print("\nBUILD STEPS (live):" if cls.build_steps else "\nBUILD STEPS: none")
        finished_at = {
            entry["step"]: str(entry["finished_at"])[:16]  # up to the minute
            for entry in cls.get_history("live")
        }
        for number, step in enumerate(cls.build_steps, start=1):
            mark = "X" if step in finished_at else " "
            print(
                f"    [{mark}] ({number:02d}) {step:<30} {finished_at.get(step, '')}".rstrip()
            )

    # -------------------------------------------------------------------------

    @classmethod
    def get_chunk_file(cls, chunk_key: int) -> Path:
        """
        Locates the parquet file corresponding to a given chunk_key.
        """
        # Try to find a hive-partitioned file
        hive_dir = cls.live_directory / f"chunk_key={chunk_key}"
        if hive_dir.exists() and hive_dir.is_dir():
            files = list(hive_dir.glob("*.parquet"))
            if files:
                return files[0]

        # Try to find sequentially numbered file
        seq_file = cls.live_directory / f"{str(chunk_key).zfill(10)}.parquet"
        if seq_file.exists():
            return seq_file

        raise FileNotFoundError(
            f"Could not locate chunk parquet for chunk_key={chunk_key}"
        )

    @classmethod
    def _write_chunk(cls, df: polars.DataFrame, path: Path):
        """
        Writes a parquet file using a temporary file first, so that an
        interrupted write never leaves behind a partial parquet file.
        """
        temp_path = path.with_suffix(".tmp")
        df.write_parquet(temp_path, compression=cls.compression_mode)
        temp_path.replace(path)

    @classmethod
    def _process_chunks(cls, transform_func, parallel_job: bool = False):
        """
        Iterates through chunk files, applies a transformation to each DataFrame,
        and saves the result to the staging directory.
        """
        files_to_process = [
            file
            for file in cls.chunk_files
            if not (
                cls.staging_directory / file.relative_to(cls.live_directory)
            ).exists()
        ]

        # this is pickled for each parallel job, so it shouldn't use the file list
        def worker(file_path: Path):
            output_path = cls.staging_directory / file_path.relative_to(
                cls.live_directory
            )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            df = transform_func(polars.read_parquet(file_path))
            cls._write_chunk(df, output_path)

        dispatch(
            files_to_process,
            worker,
            parallel="job" if parallel_job else "single",
        )

    # -------------------------------------------------------------------------

    @classproperty
    def lf(cls) -> polars.LazyFrame:
        """
        Returns a polars.LazyFrame for the datastore using scan_parquet.
        """
        is_hive = cls.live_directory.exists() and any(
            "=" in d.name for d in cls.live_directory.iterdir() if d.is_dir()
        )
        return polars.scan_parquet(
            str(cls.chunk_files_wildcard),
            hive_partitioning=is_hive,
        )

    @classmethod
    def filter(cls, **kwargs) -> polars.LazyFrame:
        """
        Filters the Datastore using django-like ORM queries.
        """

        keys = list(kwargs.keys())
        if len(keys) == 1 and keys[0] in [
            "id",
            "id__exact",
            "id__in",
            "datastore_id",
            "datastore_id__exact",
            "datastore_id__in",
        ]:
            key = keys[0]
            val = kwargs[key]
            vals = val if key.endswith("__in") else [val]

            chunk_keys = {
                (
                    cls._datastore_id_to_chunk_key(v)
                    if key.startswith("datastore_id")
                    else cls._id_to_chunk_key(v)
                )
                for v in vals
            }
            lf = cls.lf.filter(polars.col("chunk_key").is_in(list(chunk_keys)))
            return filter_polars_df(lf, **kwargs)

        return filter_polars_df(cls.lf, **kwargs)

    @classmethod
    def get_row(cls, datastore_id: int) -> polars.DataFrame:
        """
        Retrieves a single row by its datastore_id using basic polars filtering.
        Does not require reading/rewriting the entire chunk.
        """
        chunk_key = cls._datastore_id_to_chunk_key(datastore_id)
        return cls.lf.filter(
            (polars.col("chunk_key") == chunk_key)
            & (polars.col("datastore_id") == datastore_id)
        ).collect()

    @classmethod
    def sample(cls, source: str = "live", n: int = 1_000) -> polars.DataFrame:
        """
        Returns a random sample of n rows from the datastore.
        """
        files = cls.get_files(source)
        if not files:
            raise FileNotFoundError(f"{cls.name_full} has no files in {source}.")
        return polars.read_parquet(files[0], n_rows=n)

    @classmethod
    def schema(cls, source: str = "live") -> polars.Schema:
        """
        Returns the schema (column names and types) from the first chunk file.
        """
        files = cls.get_files(source)
        if not files:
            raise FileNotFoundError(f"{cls.name_full} has no files in {source}.")
        return polars.read_parquet_schema(files[0])

    @classmethod
    def count(cls, source: str = "live") -> int:
        """
        Returns the total number of rows across all chunk files. Only the
        footer of each file is read.
        """
        return sum(
            pyarrow.parquet.read_metadata(f).num_rows for f in cls.get_files(source)
        )

    # -------------------------------------------------------------------------

    @classmethod
    def update_row(cls, datastore_id: int, updates: dict):
        """
        Updates a specific row by its datastore_id. Only loads and rewrites
        the specific chunk parquet file.
        """
        chunk_key = cls._datastore_id_to_chunk_key(datastore_id)
        file = cls.get_chunk_file(chunk_key)

        df = polars.read_parquet(file)
        for col, val in updates.items():
            df = df.with_columns(
                polars.when(polars.col("datastore_id") == datastore_id)
                .then(polars.lit(val))
                .otherwise(polars.col(col))
                .alias(col)
            )
        cls._write_chunk(df, file)

    @classmethod
    def update_rows_bulk(cls, ids_to_update: list[int], updates: dict):
        """
        Evaluates the datastore_ids ahead of time to get a list of chunks,
        then iterates and updates those chunks individually.
        """

        chunk_key_to_ids = defaultdict(list)
        for datastore_id in ids_to_update:
            chunk_key = cls._datastore_id_to_chunk_key(datastore_id)
            chunk_key_to_ids[chunk_key].append(datastore_id)

        for chunk_key, ids in chunk_key_to_ids.items():
            file = cls.get_chunk_file(chunk_key)
            ids_series = polars.Series(ids)

            df = polars.read_parquet(file)
            for col, val in updates.items():
                df = df.with_columns(
                    polars.when(polars.col("datastore_id").is_in(ids_series))
                    .then(polars.lit(val))
                    .otherwise(polars.col(col))
                    .alias(col)
                )
            cls._write_chunk(df, file)

    # -------------------------------------------------------------------------

    @classmethod
    def rename_columns(cls, mapping: dict, parallel_job: bool = False):
        """
        Renames a column across all chunk files.
        """
        cls._process_chunks(lambda df: df.rename(mapping), parallel_job)

    @classmethod
    def drop_column(cls, column_name: str | list[str], parallel_job: bool = False):
        """
        Drops a column (or list of columns) across all chunk files.
        """
        cls._process_chunks(lambda df: df.drop(column_name), parallel_job)

    # update_column - decorator
    # update_table - decorator

    # -------------------------------------------------------------------------

    @classmethod
    def repartition(
        cls,
        partition_columns: str | list[str],
    ):
        """
        Scans all parquets in the live directory and sinks them to the staging
        directory using hive partitioning based on the provided columns.
        """
        cls.lf.sink_parquet(
            polars.PartitionBy(
                base_path=cls.staging_directory,
                key=partition_columns,
            ),
            mkdir=True,
        )
        logger.info("Repartition complete!")

    @classmethod
    def repartition_slow(
        cls,
        partition_column: str,
        partition_values: list = None,
        parallel_job: bool = False,
    ):
        """
        Manual alternative to repartition: iterates over each
        partition value, filters the parquets, and writes a combined.parquet per chunk.
        """

        if partition_values is None:
            logger.info(f"Looking up distinct values for {partition_column}...")
            partition_values = (
                cls.lf.select(partition_column)
                .unique()
                .collect()[partition_column]
                .to_list()
            )

        def _repartition_single_value(val):
            output_dir = cls.staging_directory / f"{partition_column}={val}"
            output_path = output_dir / "combined.parquet"
            if output_path.exists():
                logger.info(f"Skipping {partition_column}={val} - already done.")
                return

            output_dir.mkdir(parents=True, exist_ok=True)

            df = cls.lf.filter(polars.col(partition_column) == val).collect()

            if len(df) == 0:
                logger.info(f"Skipping {partition_column}={val} - no rows found.")
                return

            cls._write_chunk(df, output_path)
            logger.info(f"Repartitioned {partition_column}={val} | Rows: {len(df):,}")

        dispatch(
            partition_values,
            _repartition_single_value,
            parallel="job" if parallel_job else "single",
        )

    @classmethod
    def repartition_batched(
        cls,
        partition_columns: str | list[str],
        batch_size: int = 5,
    ) -> None:
        """
        Memory-efficient repartition that processes chunk files in batches,
        writing hive-partitioned parquet files to the staging directory. The
        batches are then merged into one combined.parquet for each partition.

        Interrupted runs continue from the batch that they stopped at. The
        `batch_size` can be changed when continuing (e.g. if memory ran out).

        Call promote_staging() after this finishes.
        """
        if isinstance(partition_columns, str):
            partition_columns = [partition_columns]
        partition_glob = "/".join(f"{column}=*" for column in partition_columns)

        # 1. Split each batch of chunk files into partitions

        # Each batch writes to many partitions at once, so its files can't be
        # used to check if it finished. Instead, the number of chunk files that
        # are done is saved after each batch.
        progress_file = cls.staging_directory / "num_files_done.txt"
        num_done = int(progress_file.read_text()) if progress_file.exists() else 0

        chunk_files = cls.chunk_files
        if num_done:
            logger.info(f"Skipping {num_done} of {len(chunk_files)} files - done")

        # the next batch may have been interrupted, so remove what it wrote
        for file in cls.staging_directory.glob(
            f"{partition_glob}/batch_{num_done:06d}.parquet"
        ):
            file.unlink()

        for batch in chunk_list(chunk_files[num_done:], batch_size):
            batch_name = f"batch_{num_done:06d}.parquet"

            def provider(args, batch_name=batch_name) -> str:
                hive_path = cls.staging_directory
                for col in args.partition_keys.columns:
                    hive_path = hive_path / f"{col}={args.partition_keys[col][0]}"
                return str(hive_path / batch_name)

            polars.scan_parquet([str(f) for f in batch]).sink_parquet(
                polars.PartitionBy(
                    base_path=cls.staging_directory,
                    key=partition_columns,
                    file_path_provider=provider,
                ),
                mkdir=True,
            )
            num_done += len(batch)
            progress_file.write_text(str(num_done))
            logger.info(f"Repartitioned {num_done} of {len(chunk_files)} files")

        # 2. Merge the batches of each partition
        for partition_dir in sorted(cls.staging_directory.glob(partition_glob)):
            # sorted so that the row order does not depend on the batches
            batch_files = sorted(partition_dir.glob("batch_*.parquet"))
            if not batch_files:
                continue

            # If this exists, an earlier run was interrupted while deleting the
            # batch files. Their rows are already in the combined file.
            combined_path = partition_dir / "combined.parquet"
            if not combined_path.exists():
                cls._write_chunk(polars.read_parquet(batch_files), combined_path)
            for file in batch_files:
                file.unlink()
            logger.info(f"Merged {len(batch_files)} batches of {partition_dir.name}")

        logger.info("Repartition complete!")

    # -------------------------------------------------------------------------

    @classmethod
    def _datastore_id_to_chunk_key(cls, datastore_id: int) -> int:
        """
        Converts a datastore_id to its corresponding chunk_key.
        """
        return datastore_id // cls.datastore_id_multiplier

    @classmethod
    def _id_to_chunk_key(cls, string_id: str | int) -> int:
        """
        Converts an ID to its corresponding chunk_key. Integer IDs are hashed
        as strings, which matches `add_chunk_key_column`.
        """
        return get_chunk_key(str(string_id), cls.num_chunks)

    @update_column(column_name="chunk_key")
    def add_chunk_key_column(
        cls,
        df: polars.DataFrame,
        source_column: str = "id",
        num_chunks: int = None,
    ):
        """
        Helper method that uses get_chunk_key to generate a new column.
        """
        num_chunks = num_chunks or cls.num_chunks

        return df[source_column].map_elements(
            lambda x: get_chunk_key(str(x), num_chunks),
            return_dtype=polars.Int32,
        )

    @update_column(column_name="datastore_id")
    def add_datastore_id_column(cls, df: polars.DataFrame):
        """
        Helper method to assign a unique sequential integer ID per row, offsetting
        the ID by a chunk_key multiplier. Uses update_column.
        """
        return (
            df.with_row_index("_row_idx").with_columns(
                (
                    polars.col("_row_idx").cast(polars.UInt64)
                    + polars.col("chunk_key").cast(polars.UInt64)
                    * polars.lit(cls.datastore_id_multiplier, dtype=polars.UInt64)
                ).alias("datastore_id")
            )
        )["datastore_id"]
