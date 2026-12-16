"""
This defines commands for building and managing datastores. All commands are
accessible through the `simmate datastores` command.
"""

import typer

from simmate.command_line.utilities import AlphabeticalGroup, list_options
from simmate.utils import logger

datastores_app = typer.Typer(rich_markup_mode="markdown", cls=AlphabeticalGroup)


@datastores_app.callback(no_args_is_help=True)
def datastores():
    """
    Commands for building and managing datastores, which hold datasets that are
    too large for the database.

    Each datastore has a live copy (the one that is used), a staging copy (made
    by the build step that is running), and an old copy (the previous live one).
    """


def select_datastore(name: str = None) -> type:
    """
    Gives the datastore with the full name provided. If there is no name, the
    user is prompted to select one.
    """
    from simmate.toolkit.datastores import get_all_datastores, get_datastore

    if name:
        return get_datastore(name)

    print("Which datastore do you want to use?")
    datastores = get_all_datastores()
    return datastores[list_options([d.name_full for d in datastores])]


@datastores_app.command("list")
def list_all():
    """
    Lists all datastores, along with their build progress, rows, and size.
    """
    import pandas

    from simmate.toolkit.datastores import get_all_datastores

    rows = []
    for datastore in get_all_datastores():
        stats = datastore.get_stats()
        rows.append(
            {
                "name": datastore.name_full,
                "build progress": stats["progress"],
                "rows": f"{stats['num_rows']:,}",
                "size": stats["size"],
            }
        )
    # numbers are already formatted, so this stops them from being parsed again
    print(pandas.DataFrame(rows).to_markdown(index=False, disable_numparse=True))


@datastores_app.command()
def stats(
    name: str = typer.Argument(
        None,
        help="The full name of the datastore (e.g. 'pubchem.compounds'). If not provided, you will be prompted.",
    ),
):
    """
    Displays the progress, rows, size, and columns of each copy of a datastore,
    as well as which build steps are finished.
    """
    select_datastore(name).show_stats()


@datastores_app.command()
def build(
    name: str = typer.Argument(
        None,
        help="The full name of the datastore (e.g. 'pubchem.compounds'). If not provided, you will be prompted.",
    ),
    start_at: str = typer.Option(
        None,
        help="The build step to start from, which runs it and all steps after it. Use this to redo steps, or if earlier steps were run in Python, as those aren't tracked. Use `simmate datastores stats` to see the steps.",
    ),
    restart: bool = typer.Option(
        False,
        "--restart",
        help="Start over from the first step (e.g. to update to new source data). This replaces the live copy.",
    ),
    confirm: bool = typer.Option(
        False,
        "--confirm",
        help="Automatically confirm the restart.",
    ),
):
    """
    Runs all build steps that haven't been run yet, promoting staging after each
    one.

    If a build is interrupted, run this again to continue from where it stopped.
    """
    if start_at and restart:
        raise typer.BadParameter(
            "Only one of `--start-at` or `--restart` can be given."
        )

    datastore = select_datastore(name)

    if restart and not confirm:
        num_rows = datastore.count()
        typer.confirm(
            f"\nWARNING: This deletes the staging copy of {datastore.name_full} and "
            f"replaces its live copy ({num_rows:,} rows) as each step finishes. \n"
            "Searches may not work until the build is done. \n\n"
            "Do you still want to continue?",
            abort=True,
        )

    datastore.build(start_at=start_at, restart=restart)


@datastores_app.command()
def run_step(
    name: str = typer.Argument(
        None,
        help="The full name of the datastore (e.g. 'pubchem.compounds'). If not provided, you will be prompted.",
    ),
    step: str = typer.Argument(
        None,
        help="The build step to run (e.g. 'add_property_columns'). If not provided, you will be prompted.",
    ),
):
    """
    Runs one build step and leaves the results in staging.

    Use `simmate datastores preview` to check the results, and then
    `simmate datastores promote` to make them live.
    """
    datastore = select_datastore(name)

    if not step:
        print("Which build step do you want to run?")
        steps = list(datastore.build_steps)
        step = steps[list_options(steps)]

    datastore.run_step(step)


@datastores_app.command()
def preview(
    name: str = typer.Argument(
        None,
        help="The full name of the datastore (e.g. 'pubchem.compounds'). If not provided, you will be prompted.",
    ),
    source: str = typer.Option(
        "live",
        help="The copy to preview. Options are 'live', 'staging', or 'old'.",
    ),
    nrows: int = typer.Option(
        5,
        "--nrows",
        "-n",
        help="The number of rows to show.",
    ),
):
    """
    Displays the first few rows of a datastore, with one line for each column.
    """
    import polars

    df = select_datastore(name).sample(source=source, n=nrows)
    # fingerprints are long and unreadable, so only their size is shown
    df = df.with_columns(
        polars.format("<{} bytes>", polars.col(column).bin.size()).alias(column)
        for column, dtype in df.schema.items()
        if dtype == polars.Binary
    )
    df.glimpse(max_items_per_column=nrows)


@datastores_app.command()
def promote(
    name: str = typer.Argument(
        None,
        help="The full name of the datastore (e.g. 'pubchem.compounds'). If not provided, you will be prompted.",
    ),
    confirm: bool = typer.Option(
        False,
        "--confirm",
        help="Automatically confirm the promotion.",
    ),
):
    """
    Makes the staging copy live. The current live copy becomes the old copy, and
    the current old copy is deleted.
    """
    datastore = select_datastore(name)
    live = datastore.get_stats("live")
    staging = datastore.get_stats("staging")

    if not staging["num_files"]:
        logger.warning("Staging has no files. Nothing to promote.")
        return

    added = [c for c in staging["columns"] if c not in live["columns"]]
    removed = [c for c in live["columns"] if c not in staging["columns"]]
    print(f"step:            {staging['step'] or 'unknown'}")
    print(f"files:           {live['num_files']:,} --> {staging['num_files']:,}")
    print(f"rows:            {live['num_rows']:,} --> {staging['num_rows']:,}")
    print(f"size:            {live['size']} --> {staging['size']}")
    print(f"added columns:   {', '.join(added) or 'none'}")
    print(f"removed columns: {', '.join(removed) or 'none'}")

    if not confirm:
        typer.confirm("\nDo you want to make the staging copy live?", abort=True)

    datastore.promote_staging()
    logger.info("Staging is now live.")


@datastores_app.command()
def rollback(
    name: str = typer.Argument(
        None,
        help="The full name of the datastore (e.g. 'pubchem.compounds'). If not provided, you will be prompted.",
    ),
    confirm: bool = typer.Option(
        False,
        "--confirm",
        help="Automatically confirm the rollback.",
    ),
):
    """
    Swaps the live and old copies, which undoes the last promotion. Run this
    again to swap them back.
    """
    datastore = select_datastore(name)
    live = datastore.get_stats("live")
    old = datastore.get_stats("old")

    if not old["num_files"]:
        logger.warning("There is no old copy. Nothing to roll back to.")
        return

    print(f"build progress: {live['progress']} --> {old['progress']}")
    print(f"rows:           {live['num_rows']:,} --> {old['num_rows']:,}")

    if not confirm:
        typer.confirm("\nDo you want to make the old copy live?", abort=True)

    datastore.rollback()
    logger.info("The old copy is now live.")


@datastores_app.command()
def clean(
    name: str = typer.Argument(
        None,
        help="The full name of the datastore (e.g. 'pubchem.compounds'). If not provided, you will be prompted.",
    ),
    staging: bool = typer.Option(
        False,
        "--staging",
        help="Delete the staging copy. This loses the progress of any unfinished step.",
    ),
    old: bool = typer.Option(
        False,
        "--old",
        help="Delete the old copy, so that `rollback` is no longer possible.",
    ),
    confirm: bool = typer.Option(
        False,
        "--confirm",
        help="Automatically confirm deletion.",
    ),
):
    """
    Deletes the staging and/or old copies to free up disk space. The live copy
    is never deleted.
    """
    if not staging and not old:
        raise typer.BadParameter("Give `--staging`, `--old`, or both.")

    datastore = select_datastore(name)

    if not confirm:
        for source, is_selected in [("staging", staging), ("old", old)]:
            if is_selected:
                stats = datastore.get_stats(source)
                print(f"{source}: {stats['num_rows']:,} rows ({stats['size']})")
        typer.confirm("\nDo you want to delete these files?", abort=True)

    datastore.clean(staging=staging, old=old)
    logger.info("Done! :sparkles:")
