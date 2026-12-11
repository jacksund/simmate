from .base import StirringHotPlateErrorHandler


class NoValidTemperature(StirringHotPlateErrorHandler):
    """
    The temperature probe isn't giving valid readings.

    The hot plate already turns its heater off whenever a reading is invalid.
    This handler keeps it off once that goes on for too long to be a glitch.
    """

    window: float = 10
    """
    How long (in seconds) to go without a valid reading.
    """

    def check(self, device) -> str | None:
        samples = self.get_samples(device, self.window)
        if not samples or any(temp is not None for _, temp, _ in samples):
            return None

        return (
            f"No valid temperature reading for over {self.window:g} seconds. The "
            "probe may be unplugged or broken, or its wiring may be loose or "
            "shorted."
        )
