from simmate.database.core import DatabaseTable, table_column

from .stirring_hot_plate import StirringHotPlate


class StirringHotPlateReading(DatabaseTable):
    """
    A snapshot of a stirring hot plate, recorded by the device at each sync
    with the server (every few seconds while it runs).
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
    """

    heater_duty = table_column.FloatField(blank=True, null=True)
    """
    The fraction of time (0 to 1) that the heater was on since the previous
    reading.
    """
