import time

from .base import Controller


class TimeProportional(Controller):
    """
    A time-proportional controller (PWM) based on a proportional band.

    This controller calculates a duty cycle based on the error between the
    setpoint and the input, scaled across a proportional band. It then modulates
    a digital output (On/Off) over a fixed cycle time to approximate a
    continuous output.

    On its own, the proportional band makes it settle short of the setpoint. For
    example, a heater needs some duty to make up for the heat that is lost, and it
    only gets that duty while it is below the setpoint. Set `integral_time` to
    correct this offset over time.
    """

    def __init__(
        self,
        setpoint: float = 0,
        proportional_band: float = 10.0,
        cycle_time: float = 1.0,
        integral_time: float = None,
        on_output: float = 1.0,
        off_output: float = 0.0,
        auto_mode: bool = True,
    ):
        """
        Initialize a new TimeProportional controller.

        Args:
            setpoint: The target value the controller tries to maintain.
            proportional_band: The range over which the duty cycle is scaled
                from 0% to 100%. For heating, if error >= proportional_band,
                duty cycle is 100%. If error <= 0, duty cycle is 0%.
            cycle_time: The duration (in seconds) of one full PWM cycle.
            integral_time: How quickly (in seconds) to correct a steady offset
                from the setpoint. Each `integral_time` that an error lasts, it
                adds the duty that the proportional band gives it (e.g. with a
                band of 20, an error of 2 adds 10% duty). Shorter times settle
                faster but overshoot more. None turns this off, so the controller
                settles short of the setpoint.
            on_output: The output value during the 'On' portion of the cycle.
            off_output: The output value during the 'Off' portion of the cycle.
            auto_mode: Whether the controller is enabled.
        """
        self.setpoint = setpoint
        self.proportional_band = proportional_band
        self.cycle_time = cycle_time
        self.integral_time = integral_time
        self.on_output = on_output
        self.off_output = off_output
        self.auto_mode = auto_mode
        self._last_output = off_output

        self._cycle_start_time = time.monotonic()
        self._integral = 0.0  # the duty (0 to 1) added to correct an offset
        self._last_eval_time = None

    def eval(self, input_: float, dt: float = None) -> float:
        """
        Update the controller state and return the output based on PWM.

        Args:
            input_: The current measurement of the system being controlled.
            dt: The time step since the last update. Optional, and only used
                with `integral_time`. If None, the real elapsed time is used.

        Returns:
            The controller output (either on_output or off_output).
        """
        if not self.auto_mode:
            return self._last_output

        now = time.monotonic()

        # Assuming heating mode: positive error (input < setpoint) increases duty
        error = self.setpoint - input_
        proportional = error / self.proportional_band

        if self.integral_time:
            if dt is None:
                # a long gap (e.g. while the heater was off) isn't counted at once
                dt = (
                    min(now - self._last_eval_time, self.cycle_time)
                    if self._last_eval_time is not None
                    else 0
                )
            # Only integrate near the setpoint, and not while the duty is pinned
            # at 0% or 100%. Otherwise the integral builds up while far from the
            # setpoint (e.g. while heating up), which causes overshoot.
            if (
                abs(error) < self.proportional_band / 2
                and 0 < proportional + self._integral < 1
            ):
                self._integral += proportional * dt / self.integral_time
                self._integral = min(max(self._integral, 0), 1)
        self._last_eval_time = now

        # Calculate duty cycle (0.0 to 1.0)
        duty_cycle = min(max(proportional + self._integral, 0), 1)

        elapsed_in_cycle = now - self._cycle_start_time

        if elapsed_in_cycle >= self.cycle_time:
            self._cycle_start_time = now
            elapsed_in_cycle = 0.0

        on_time = duty_cycle * self.cycle_time

        if elapsed_in_cycle < on_time:
            self._last_output = self.on_output
        else:
            self._last_output = self.off_output

        return self._last_output

    def reset(self):
        """
        Clears the integral, so that an offset corrected in the past (e.g.
        before the heater was turned off) doesn't carry over.
        """
        self._integral = 0.0
        self._last_eval_time = None

    def __repr__(self):
        return (
            f"{self.__class__.__name__}("
            f"setpoint={self.setpoint!r}, proportional_band={self.proportional_band!r}, "
            f"cycle_time={self.cycle_time!r}, integral_time={self.integral_time!r}, "
            f"on_output={self.on_output!r}, off_output={self.off_output!r}, "
            f"auto_mode={self.auto_mode!r}"
            ")"
        )
