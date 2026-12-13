from simmate.database.core import table_column

from .device import Device


class StirringHotPlate(Device):
    """
    A stirring hot plate run from a Raspberry Pi. This table stores the
    hot plate's wiring and its current targets. The Pi reads the targets on
    every sync, so changing them here updates the running hot plate.

    Readings over time are stored in `StirringHotPlateReading`.

    The hardware itself is controlled by
    `simmate.apps.lab_automation.devices.StirringHotPlate`.
    """

    class Meta:
        db_table = "lab_automation__stirring_hot_plates"

    @classmethod
    def get_web_queryset(cls):
        # the device table shows each owner & location (one query, not one per row)
        return cls.objects.select_related("owner", "location")

    # -------------------------------------------------------------------------

    # Hardware settings (reported by the device when it starts)

    stirrer_forward_pin = table_column.IntegerField(blank=True, null=True)
    """
    The GPIO pin that spins the stirrer motor forward.
    """

    stirrer_backward_pin = table_column.IntegerField(blank=True, null=True)
    """
    The GPIO pin that spins the stirrer motor backward.
    """

    heater_pin = table_column.IntegerField(blank=True, null=True)
    """
    The GPIO pin that switches the heater's solid state relay (SSR).
    """

    temp_sensor_id = table_column.CharField(max_length=50, blank=True, null=True)
    """
    The ID of the DS18B20 temperature probe (e.g. "28-0123456789ab").
    """

    # -------------------------------------------------------------------------

    # Targets (read by the device on every sync)

    target_temperature = table_column.FloatField(blank=True, null=True)
    """
    The temperature (in °C) to hold the hot plate at. When empty, the heater
    is off.
    """

    target_stir_speed = table_column.FloatField(default=0)
    """
    The stirrer speed, from -1 (full speed backward) to 1 (full speed
    forward). 0 stops the stirrer. When the stir cycle alternates direction,
    this is the direction of its first run.
    """

    stir_on_time = table_column.FloatField(blank=True, null=True)
    """
    How long (in seconds) the stirrer runs in each stir cycle, including
    ramping up. When empty, the stirrer runs continuously.
    """

    stir_off_time = table_column.FloatField(default=0)
    """
    How long (in seconds) the stirrer pauses after each run of the stir cycle,
    including ramping down. 0 goes straight into the next run.
    """

    stir_alternate = table_column.BooleanField(default=False)
    """
    Whether the stirrer reverses direction every stir cycle.
    """

    # -------------------------------------------------------------------------

    @property
    def stir_cycle_label(self) -> str:
        """
        A short description of the stir cycle for the web UI (e.g. "5 s on /
        55 s off, alternating").
        """
        if self.stir_on_time is None:
            return "Continuous"
        if not self.stir_off_time:
            if self.stir_alternate:
                return f"Reverses every {self.stir_on_time:g} s"
            return "Continuous"  # it never pauses or reverses
        label = f"{self.stir_on_time:g} s on / {self.stir_off_time:g} s off"
        return label + (", alternating" if self.stir_alternate else "")
