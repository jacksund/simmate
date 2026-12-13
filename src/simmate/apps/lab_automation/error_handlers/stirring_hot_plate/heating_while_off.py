from .base import StirringHotPlateErrorHandler


class HeatingWhileOff(StirringHotPlateErrorHandler):
    """
    The temperature keeps rising even though the heater is off.

    This is usually a relay (SSR) that is stuck on, which is how they tend to
    fail. The device can't cut the power in this case, so all that this handler
    can do is alert someone.
    """

    window: float = 600
    """
    How long (in seconds) the heater must be off. This is long because the hot
    plate is hotter than its bath, so a healthy one also keeps heating the bath
    for several minutes after it turns off.
    """

    min_rise: float = 2.5
    """
    The temperature rise (in °C) needed in each half of the window. Checking both
    halves skips rises that are ending (e.g. from a hot plate cooling down) and
    ones that happened all at once (e.g. the probe was moved to a warmer bath).
    """

    def check(self, device) -> str | None:
        samples = self.get_samples(device, self.window)
        if not samples or any(heater_on for _, _, heater_on in samples):
            return None

        temperatures = [temp for _, temp, _ in samples if temp is not None]
        if len(temperatures) < 3:
            return None
        start, middle, end = (
            temperatures[0],
            temperatures[len(temperatures) // 2],
            temperatures[-1],
        )
        if middle - start < self.min_rise or end - middle < self.min_rise:
            return None

        return (
            f"The temperature rose {end - start:.1f} °C in {self.window / 60:g} "
            f"minutes while the heater was off (now {end:.1f} °C). UNPLUG THE HOT "
            "PLATE from the wall, because its relay (SSR) may be stuck on. If so, "
            "it can't be turned off any other way. This can also be caused by an "
            "exothermic reaction."
        )
