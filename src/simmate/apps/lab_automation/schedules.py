from simmate.compute import schedule
from simmate.config import settings
from simmate.utils import logger

from .models import StirringHotPlateReading

if settings.lab_automation.archive_readings_after_days:

    @schedule(interval="daily", at="04:30")
    def run_archive_hot_plate_readings():
        """
        Nightly move of old hot plate readings out of the database and into
        monthly parquet files (uploaded to the private s3 bucket, if there is
        one). See `StirringHotPlateReading.archive_old`.

        Enable with `lab_automation.archive_readings_after_days: 60` (or
        another number of days) in your settings.
        """
        nreadings = StirringHotPlateReading.archive_old(
            days=settings.lab_automation.archive_readings_after_days
        )
        logger.info(f"Archived {nreadings} hot plate readings")
