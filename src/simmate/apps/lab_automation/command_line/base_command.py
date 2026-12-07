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


# All commands are organized into other files, so we need to manually register
# them to our base "simmate-lab" command here.
lab_app.add_typer(hotplate_app, name="hotplate")
