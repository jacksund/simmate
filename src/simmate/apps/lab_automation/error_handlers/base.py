from abc import ABC, abstractmethod

from django.utils.functional import classproperty


class DeviceErrorHandler(ABC):
    """
    Base class for checks that find hardware failures while a device runs.

    These are like the `ErrorHandler`s of workflows, except that they check a
    running device instead of a calculation's folder. They run on the computer
    that controls the device, so they work even when the Simmate server can't be
    reached.

    Name handlers after the failure mode (what the device can see going wrong)
    rather than its cause. Different causes often look the same to a device. For
    example, a hot plate that is unplugged and a probe that isn't in the bath
    both look like a heater that does nothing. So `correct` should be safe for
    the worst possible cause, and the message from `check` should list them all.

    Example:
    ```python
    from simmate.apps.lab_automation.error_handlers import DeviceErrorHandler

    class TooHot(DeviceErrorHandler):

        max_temperature = 100

        def check(self, device) -> str | None:
            if device.temperature and device.temperature > self.max_temperature:
                return f"The temperature is over {self.max_temperature} °C."

        def correct(self, device) -> str:
            device.set_temperature(None)
            return "Turned the heater off."
    ```
    """

    @classproperty
    def name(cls) -> str:
        """
        The name of the handler, which is also the name of the error.
        """
        return cls.__name__

    @abstractmethod
    def check(self, device) -> str | None:
        """
        Looks for the error. This is called often while the device runs (e.g.
        every second), so it should be fast.

        Args:
            device: The running device (e.g. a `StirringHotPlate`).

        Returns:
            A message for the user that says what is wrong and the possible
            causes, or None if there is no error.
        """

    @abstractmethod
    def correct(self, device) -> str:
        """
        Puts the device in a safe state. This is called once, when `check` first
        finds the error.

        Args:
            device: The running device (e.g. a `StirringHotPlate`).

        Returns:
            What was done, for the device's log.
        """
