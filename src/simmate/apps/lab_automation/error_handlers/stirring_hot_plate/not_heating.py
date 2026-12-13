from .base import StirringHotPlateErrorHandler


class NotHeating(StirringHotPlateErrorHandler):
    """
    The heater is on (almost) all the time, but the temperature isn't rising.

    This is harmless if the hot plate has no power. But it looks the same when
    the probe isn't in the bath, where the bath would overheat.

    Note this doesn't check if the target was reached, because hot plates often
    settle a few degrees below it.
    """

    window: float = 600
    """
    How long (in seconds) the heater must be on. Large baths heat up slowly, so
    a shorter window risks false alarms.
    """

    min_duty: float = 0.9
    """
    The fraction of the time (0 to 1) that the heater must be on.
    """

    min_rise: float = 2
    """
    The temperature rise (in °C) over the window that counts as heating.
    """

    def check(self, device) -> str | None:
        samples = self.get_samples(device, self.window)
        if not samples:
            return None
        # the heater is always off during invalid readings, so they are left out
        samples = [sample for sample in samples if sample[1] is not None]
        if not samples:
            return None

        duty = sum(heater_on for _, _, heater_on in samples) / len(samples)
        rise = samples[-1][1] - samples[0][1]
        if duty < self.min_duty or rise >= self.min_rise:
            return None

        return (
            f"The heater was on for {self.window / 60:g} minutes, but the "
            f"temperature only changed by {rise:+.1f} °C (now {samples[-1][1]:.1f} "
            "°C). Check that the probe is in the bath, and that the hot plate is "
            "plugged in and turned on. Its relay (SSR) may also be broken, or the "
            "bath may be too large for the hot plate to heat."
        )
