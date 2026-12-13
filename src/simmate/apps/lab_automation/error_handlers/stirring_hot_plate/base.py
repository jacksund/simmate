from ..base import DeviceErrorHandler

# NOTE: the default thresholds of these handlers were picked using simulated baths
# (from 0.1 L of water to 4 L of water, plus oil baths and metal blocks), not real
# data.


class StirringHotPlateErrorHandler(DeviceErrorHandler):
    """
    Base class for the error handlers of a `StirringHotPlate`.

    All of them turn off the heater but leave the stirrer on, so that a reaction
    isn't left without stirring.
    """

    def correct(self, device) -> str:
        device.set_temperature(None)
        return "The heater stays off until a new target temperature is set."

    @staticmethod
    def get_samples(device, window: float) -> list[tuple] | None:
        """
        Gets the hot plate's latest `history`.

        Args:
            device: The running `StirringHotPlate`.
            window: How far back to go (in seconds).

        Returns:
            The (time, temperature, heater_on) samples in the window, or None if
            the history doesn't go back that far yet.
        """
        # this can be replaced by another thread, so we only look it up once
        history = device.history
        if not history:
            return None
        start_time = history[-1][0] - window
        if history[0][0] > start_time:
            return None
        return [sample for sample in history if sample[0] >= start_time]
