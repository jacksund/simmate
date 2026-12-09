"""
This defines the base "simmate-lab" command that all other commands stem from.
"""

import typer

from .hotplate import hotplate_app

lab_app = typer.Typer(
    rich_markup_mode="markdown",
    add_completion=False,
)


@lab_app.callback(no_args_is_help=True)
def base_command():
    """
    Commands for running lab devices (e.g. from a Raspberry Pi) that report
    their readings to a Simmate server.
    """


@lab_app.command()
def setup():
    """
    Sets up this Raspberry Pi to run lab devices.

    Each step is checked first and only fixed if needed, so this is also safe
    to run again as a check:

    1. installs `lgpio` (the GPIO backend for gpiozero) with apt
    2. lets this venv see system packages, so it can import `lgpio`
    3. turns on 1-wire, which DS18B20 temperature probes use
    4. adds you to the `gpio` group

    Steps 1, 3, and 4 use sudo, so you may be asked for your password.
    """
    import getpass
    import grp
    import os
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    from simmate.utils import logger

    # Every step below changes the system with sudo, so only run on a Pi
    model_file = Path("/proc/device-tree/model")
    if not model_file.exists() or "Raspberry Pi" not in model_file.read_text():
        logger.error("`simmate-lab setup` only works on a Raspberry Pi.")
        raise typer.Exit(code=1)

    # As root, the steps below would set up root instead of you (e.g. adding
    # root to the gpio group), so sudo is only used for the commands that need it
    if os.geteuid() == 0:
        logger.error(
            "Run `simmate-lab setup` without sudo. It asks for sudo itself when needed."
        )
        raise typer.Exit(code=1)

    logger.info("Checking this Pi for lab device setup...")
    needs_reboot = False
    needs_relogin = False

    # 1. lgpio comes from apt because PyPI has no build of it for Python 3.13
    status = subprocess.run(
        ["dpkg-query", "-W", "-f=${Status}", "python3-lgpio"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    if status == "install ok installed":
        logger.info("python3-lgpio is installed :heavy_check_mark:")
    else:
        command = ["sudo", "apt", "install", "-y", "python3-lgpio"]
        logger.info(f"Installing python3-lgpio: `{' '.join(command)}`")
        subprocess.run(command, check=True)

    # 2. The venv needs to see the system's packages to import lgpio. This
    # only works when the venv was made from the system Python, because apt
    # packages are only installed for that Python.
    if sys.prefix == sys.base_prefix:
        logger.info("Not in a venv, so system packages are visible :heavy_check_mark:")
    elif sys.base_prefix != "/usr":
        logger.error(
            f"This venv uses the Python at {sys.base_prefix}, which can't load "
            "apt packages like lgpio. Recreate the venv with the system Python, "
            "then run this command again:\n"
            "    uv venv --system-site-packages --python /usr/bin/python3\n"
            "    uv sync --all-extras"
        )
        raise typer.Exit(code=1)
    else:
        config_file = Path(sys.prefix) / "pyvenv.cfg"
        setting = "include-system-site-packages = true"
        lines = config_file.read_text().splitlines()
        if setting in lines:
            logger.info("This venv can see system packages :heavy_check_mark:")
        else:
            logger.info(f"Setting `{setting}` in {config_file}")
            lines = [
                line
                for line in lines
                if not line.startswith("include-system-site-packages")
            ]
            config_file.write_text("\n".join(lines + [setting]) + "\n")

    # 3. 1-wire shows up in /sys once it is turned on and the Pi is rebooted
    if Path("/sys/bus/w1/devices").exists():
        logger.info("1-wire is on :heavy_check_mark:")
    elif not shutil.which("raspi-config"):
        logger.warning(
            "1-wire is off and raspi-config wasn't found to turn it on. To use "
            "DS18B20 probes, add `dtoverlay=w1-gpio` to /boot/firmware/config.txt "
            "and reboot."
        )
    else:
        command = ["sudo", "raspi-config", "nonint", "do_onewire", "0"]  # 0 = on
        logger.info(f"Turning on 1-wire: `{' '.join(command)}`")
        subprocess.run(command, check=True)
        needs_reboot = True

    # 4. The gpio group can use the GPIO pins without root. Group changes only
    # apply to new logins, so this checks the groups of the current session.
    if "gpio" in [grp.getgrgid(group_id).gr_name for group_id in os.getgroups()]:
        logger.info("You are in the gpio group :heavy_check_mark:")
    else:
        command = ["sudo", "usermod", "-aG", "gpio", getpass.getuser()]
        logger.info(f"Adding you to the gpio group: `{' '.join(command)}`")
        subprocess.run(command, check=True)
        needs_relogin = True

    # Check that gpiozero can use lgpio. This uses a new Python process
    # because changes to pyvenv.cfg only apply to new processes.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from gpiozero.pins.lgpio import LGPIOFactory; LGPIOFactory()",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        logger.info("gpiozero can use lgpio :heavy_check_mark:")
    else:
        # the last line of the traceback has the reason
        logger.warning(
            f"gpiozero can't use lgpio yet: {result.stderr.strip().splitlines()[-1]}"
        )

    if needs_reboot:
        logger.warning(
            "Reboot the Pi (`sudo reboot`) to finish setup, then run "
            "`simmate-lab setup` again to check everything."
        )
    elif needs_relogin:
        logger.warning(
            "Log out and back in to finish joining the gpio group, then run "
            "`simmate-lab setup` again to check everything."
        )
    elif result.returncode != 0:
        raise typer.Exit(code=1)
    else:
        logger.info("This Pi is ready to run lab devices.")


# All commands are organized into other files, so we need to manually register
# them to our base "simmate-lab" command here.
lab_app.add_typer(hotplate_app, name="hotplate")
