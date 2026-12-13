from .base import StirringHotPlateErrorHandler


class SuddenTemperatureDrop(StirringHotPlateErrorHandler):
    """
    The temperature fell faster than a bath can cool down.

    This is mostly for probes that fall out of the bath. The heater would then
    stay fully on, because the probe reads the cooler air and not the bath.

    Baths close to room temperature can't drop by enough to be found here. Those
    are left to `NotHeating`.
    """

    window: float = 60
    """
    How far back (in seconds) to look for a higher temperature.
    """

    max_drop: float = 10
    """
    The smallest drop (in °C) that is an error.
    """

    def check(self, device) -> str | None:
        # without a target, the probe was likely taken out because the run is done
        if device.temp_controller.setpoint is None or device.temperature is None:
            return None
        samples = self.get_samples(device, self.window)
        if not samples:
            return None

        highest = max(temp for _, temp, _ in samples if temp is not None)
        if highest - device.temperature < self.max_drop:
            return None

        return (
            f"The temperature fell from {highest:.1f} to {device.temperature:.1f} °C "
            f"in under {self.window:g} seconds. The probe may have fallen out of "
            "the bath, or the bath may have spilled. This can also be caused by "
            "adding a lot of cold liquid."
        )
