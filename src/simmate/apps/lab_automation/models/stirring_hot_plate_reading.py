from datetime import timedelta

import polars
from django.utils import timezone

from simmate.config import settings
from simmate.database.core import DatabaseTable, table_column
from simmate.database.external_connectors.s3 import SimmatePrivateS3Bucket
from simmate.utils import get_directory, logger

from .stirring_hot_plate import StirringHotPlate


class StirringHotPlateReading(DatabaseTable):
    """
    A snapshot of a stirring hot plate, recorded by the device at each sync
    with the server (every few seconds while it runs).

    Old readings can be moved out of the database and into monthly parquet
    files with `archive_old` (see `lab_automation.archive_readings_after_days`
    in your settings to do this nightly).
    """

    class Meta:
        db_table = "lab_automation__stirring_hot_plate_readings"

    @classmethod
    def get_web_queryset(cls):
        # the readings table links to each hot plate (one query, not one per row)
        return cls.objects.select_related("hot_plate")

    # -------------------------------------------------------------------------

    hot_plate = table_column.ForeignKey(
        StirringHotPlate,
        on_delete=table_column.CASCADE,
        related_name="readings",
    )
    """
    The hot plate that this reading is from.
    """

    timestamp = table_column.DateTimeField(db_index=True)
    """
    When the reading was taken on the device. This can be earlier than
    `created_at` when the device was offline and sent its readings later.
    """

    temperature = table_column.FloatField(blank=True, null=True)
    """
    The temperature (in °C) measured by the hot plate's probe.
    """

    target_temperature = table_column.FloatField(blank=True, null=True)
    """
    The temperature (in °C) that the hot plate was set to. Empty when the
    heater was off.
    """

    stir_speed = table_column.FloatField(blank=True, null=True)
    """
    The stirrer speed, from -1 (full speed backward) to 1 (full speed forward).
    During a stir cycle, this is the speed while stirring (and the direction of
    the cycle's first run).
    """

    stir_on_time = table_column.FloatField(blank=True, null=True)
    """
    How long (in seconds) the stirrer ran in each stir cycle. Empty when it
    stirred continuously.
    """

    stir_off_time = table_column.FloatField(blank=True, null=True)
    """
    How long (in seconds) the stirrer paused after each run of the stir cycle.
    """

    stir_alternate = table_column.BooleanField(blank=True, null=True)
    """
    Whether the stirrer reversed direction every stir cycle.
    """

    heater_duty = table_column.FloatField(blank=True, null=True)
    """
    The fraction of time (0 to 1) that the heater was on since the previous
    reading.
    """

    # -------------------------------------------------------------------------

    @classmethod
    def archive_old(cls, days: float = 60) -> int:
        """
        Moves old readings out of the database and into one parquet file per
        month (by UTC date), with the readings of every hot plate. A month is
        only archived once all of it is older than `days`, so the database
        keeps between `days` and `days` + 31 days of readings.

        Each file is saved to
        `~/simmate/lab_automation/archive/stirring_hot_plate_readings/` (e.g.
        `2026-11.parquet`) and kept there. When `s3.bucket` is set in your
        settings, it is also uploaded to the private bucket (see
        `SimmatePrivateS3Bucket`) under the same folder, starting at
        `lab_automation/`. Readings are only deleted once their file is saved
        (and uploaded).

        If a month was already archived (e.g. a device sent readings late),
        its new readings are added to the existing file.

        The files have the same columns as this table, so a month can be
        loaded back into the database with `load_archive`, or read directly
        with `polars.read_parquet`.

        Args:
            days: Only archive months that ended more than this many days ago.

        Returns:
            The number of readings archived.
        """
        cutoff = timezone.now() - timedelta(days=days)
        # the start of the cutoff's month, so only whole months come before it
        archive_before = cutoff.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        archive_dir = get_directory(
            settings.config_directory
            / "lab_automation"
            / "archive"
            / "stirring_hot_plate_readings"
        )
        bucket = SimmatePrivateS3Bucket if SimmatePrivateS3Bucket.bucket else None

        total = 0
        # one month per loop, starting with the oldest
        while oldest := (
            cls.objects.filter(timestamp__lt=archive_before)
            .order_by("timestamp")
            .first()
        ):
            month_start = oldest.timestamp.astimezone(archive_before.tzinfo).replace(
                day=1, hour=0, minute=0, second=0, microsecond=0
            )
            month_end = (month_start + timedelta(days=32)).replace(day=1)
            readings = cls.objects.filter(
                timestamp__gte=month_start,
                timestamp__lt=month_end,
            )

            # Columns that are empty for a whole month (e.g. the heater was
            # always off) would otherwise have no type
            new_readings = readings.to_dataframe(engine="polars").cast(
                {
                    "temperature": polars.Float64,
                    "target_temperature": polars.Float64,
                    "stir_speed": polars.Float64,
                    "stir_on_time": polars.Float64,
                    "stir_off_time": polars.Float64,
                    "stir_alternate": polars.Boolean,
                    "heater_duty": polars.Float64,
                }
            )

            # Add to the month's file if it was archived before. The copy in
            # s3 is used first, since the local one may be missing or older.
            filename = archive_dir / f"{month_start:%Y-%m}.parquet"
            s3_key = (
                f"lab_automation/archive/stirring_hot_plate_readings/{filename.name}"
            )
            if bucket and s3_key in bucket.list_keys(prefix=s3_key):
                bucket.client.download_file(bucket.bucket, s3_key, str(filename))
            if filename.exists():
                # (diagonal, because older files may be missing newer columns)
                df = polars.concat(
                    [polars.read_parquet(filename), new_readings],
                    how="diagonal_relaxed",
                ).unique("id", keep="last")
            else:
                df = new_readings
            df.sort("timestamp").write_parquet(filename)
            if bucket:
                bucket.upload_file(filename, s3_key)

            # Only the readings that were saved are deleted. Any that came in
            # since then have higher ids and are archived on the next run.
            ndeleted, _ = readings.filter(id__lte=new_readings["id"].max()).delete()
            total += ndeleted
            logger.info(
                f"Archived {ndeleted} readings from {month_start:%Y-%m} to {filename}"
                + (
                    f" and s3://{bucket.bucket}/{s3_key}"
                    if bucket
                    else " (only on this computer because `s3.bucket` isn't set)"
                )
            )

        return total
