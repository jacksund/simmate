import click
import typer
from rich import print
from typer.core import TyperGroup


class AlphabeticalGroup(TyperGroup):
    """
    A Typer group that lists its commands and subgroups in alphabetical order
    (rather than the order they were registered in).
    """

    def list_commands(self, ctx: click.Context) -> list[str]:
        return sorted(self.commands)


def list_options(options: list[str]) -> int:
    """
    Prints a numbered list of options and prompts the user to select one.

    For example, `["item1", "item2", "item3"]` would print...
    ```
        (01) item1
        (02) item2
        (03) item3
    ```

    Args:
        options: The options to choose from. If there is only one, it is
            selected without prompting the user.

    Returns:
        The index of the selected option in the `options` list, which starts
        from 0 (e.g. 0 is returned if item1 was selected).
    """

    # if only one option is given, we want to save the user time and just move to
    # the next step
    if len(options) == 1:
        print(f"Automatically selected `{options[0]}` as it is the only option.")
        return 0

    for i, item in enumerate(options):
        number = str(i + 1).zfill(2)
        print(f"\t({number}) {item}")

    # Have the user select an option. We use -1 because indexing count is from 0, not 1.
    selected_index = typer.prompt("\n\nPlease choose a number", type=int) - 1

    if selected_index >= len(options) or selected_index < 0:
        raise typer.BadParameter(
            "Number does not match any the options provided. Exiting."
        )

    print(f"You have selected `{options[selected_index]}`.")

    return selected_index
