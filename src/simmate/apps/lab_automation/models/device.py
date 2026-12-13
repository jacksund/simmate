from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone

from simmate.database.core import DatabaseTable, table_column


class Device(DatabaseTable):
    """
    Base table for lab devices (e.g. a stirring hot plate) that are run from a
    separate computer, such as a Raspberry Pi, and report back to the Simmate
    server through its API.

    Each device type has its own table that inherits from this one and adds
    its hardware settings and targets. The `updated_at` column doubles as the
    device's heartbeat because the device saves its status on every sync.
    """

    class Meta:
        abstract = True

    stale_after: timedelta = timedelta(minutes=1)
    """
    A running device that hasn't synced within this time is considered
    offline (e.g. the computer lost power or network).
    """

    # -------------------------------------------------------------------------

    name = table_column.CharField(max_length=75, unique=True)
    """
    The unique name of the device (e.g. "Hotplate 1"). This is the name given
    when starting the device from the command line.
    """

    status_options = ["Running", "Stopped", "Failed"]
    status = table_column.CharField(max_length=20, default="Stopped")
    """
    The last status reported by the device. Must be one of `status_options`.
    Note that a "Running" device might have gone offline without reporting
    (see `is_online`).
    """

    error = table_column.CharField(max_length=75, blank=True, null=True)
    """
    The name of the hardware failure that the device last found (e.g.
    "SuddenTemperatureDrop"), if it hasn't been cleared yet. These come from the
    device's error handlers (see `simmate.apps.lab_automation.error_handlers`).
    Unlike a "Failed" status, the device can still be running.
    """

    error_message = table_column.TextField(blank=True, null=True)
    """
    What went wrong and its possible causes, if there is an `error`.
    """

    warning = table_column.CharField(max_length=75, blank=True, null=True)
    """
    The name of a problem that the running device found but that only needs
    someone's attention (e.g. "TemperatureOffTarget"). The device keeps running
    as is, and this clears once the problem goes away.
    """

    warning_message = table_column.TextField(blank=True, null=True)
    """
    What the problem is and its possible causes, if there is a `warning`.
    """

    owner = table_column.ForeignKey(
        User,
        on_delete=table_column.PROTECT,
        related_name="+",
        blank=True,
        null=True,
    )
    """
    The user that last started the device.
    """

    location = table_column.ForeignKey(
        "inventory_management.StorageLocation",
        on_delete=table_column.SET_NULL,
        related_name="+",
        blank=True,
        null=True,
    )
    """
    Where the device is kept (e.g. a fume hood or bench), if known. This is set
    from the web UI, rather than reported by the device.
    """

    computer_system = table_column.CharField(max_length=75, blank=True, null=True)
    """
    The hostname of the computer (e.g. a Raspberry Pi) that runs the device.
    """

    shutdown_flag = table_column.BooleanField(default=False)
    """
    When set to True, the device will stop at its next sync with the server.
    This works even when `remote_control` is off.
    """

    remote_control = table_column.BooleanField(default=True)
    """
    Whether the device applies target changes made on the server. When off,
    the device keeps the targets it was started with, and the server's targets
    are overwritten with the device's at every sync. Set by the device when it
    starts (e.g. `simmate-lab hotplate start --no-remote-control`).
    """

    # -------------------------------------------------------------------------

    @property
    def is_online(self) -> bool:
        """
        Whether the device is running and has synced with the server recently.
        """
        return (
            self.status == "Running"
            and self.updated_at is not None
            and timezone.now() - self.updated_at < self.stale_after
        )

    def is_operator(self, user: User) -> bool:
        """
        Whether a user can control this device from the web UI (change its
        targets or stop it). Only its owner and superusers can.
        """
        return bool(
            user
            and user.is_authenticated
            and (user.is_superuser or user.id == self.owner_id)
        )
