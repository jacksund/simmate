from .base import StirringHotPlateErrorHandler


class TemperatureOffTarget(StirringHotPlateErrorHandler):
    """
    The temperature is far from the target and isn't getting any closer.

    This is a warning, so the hot plate keeps running as is. It is often the first
    sign of a failure that is too slow for the errors to find, like a hot plate
    that was unplugged once the bath was already hot (the bath then cools slowly,
    and the heater is only partly on because the bath is still near its target).

    It waits until the target has been the same for `window`, so heating up or
    cooling down to a new target doesn't count.
    """

    is_warning = True

    tolerance: float = 5
    """
    How far (in °C) from the target the temperature can be, above or below.
    """

    window: float = 600
    """
    How long (in seconds) the target must stay the same before checking. The
    progress toward the target is also measured over this time.
    """

    min_progress: float = 1
    """
    How much closer (in °C) to the target the temperature must get over the
    window to count as still heating up or cooling down.
    """

    def check(self, device) -> str | None:
        target = device.temp_controller.setpoint
        temperature = device.temperature
        if target is None or temperature is None:
            return None
        samples = self.get_samples(device, self.window)
        if not samples or samples[-1][0] - device.target_time < self.window:
            return None

        # Once warned, the temperature must come a bit closer to clear it, so
        # that a bath sitting right at the limit doesn't warn over and over.
        warning = device.warning
        is_active = warning and warning["name"] == self.name
        tolerance = self.tolerance - 1 if is_active else self.tolerance
        offset = temperature - target
        if abs(offset) <= tolerance:
            return None

        # the temperature at the start of the window
        start = next(temp for _, temp, _ in samples if temp is not None)
        if abs(start - target) - abs(offset) >= self.min_progress:
            return None

        if offset < 0:
            return (
                f"The temperature is {-offset:.1f} °C below the target "
                f"({temperature:.1f} vs {target:g} °C) and isn't rising. The hot "
                "plate may be unplugged or turned off, its relay (SSR) may have "
                "failed, or the probe may be slipping out of the bath (e.g. as the "
                "bath evaporates). If the bath settled there, it may be too large "
                "or too exposed for the hot plate to heat."
            )
        return (
            f"The temperature is {offset:.1f} °C above the target "
            f"({temperature:.1f} vs {target:g} °C) and isn't falling. If it keeps "
            "rising, UNPLUG THE HOT PLATE from the wall, because its relay (SSR) "
            "may be stuck on. This can also be caused by an exothermic reaction or "
            "another source of heat."
        )
