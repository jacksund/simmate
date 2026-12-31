from simmate.database.core import DatabaseTable, table_column


class Puzzle(DatabaseTable):
    # Do not add this table to the `website.data` setting. The data explorer
    # would show the solutions to everyone.

    class Meta:
        db_table = "puzzles_and_games__puzzles"
        constraints = [
            table_column.UniqueConstraint(
                fields=["game", "date"],
                name="unique_puzzle_per_day",
            )
        ]

    archive_days = 60
    """
    How many days back puzzles can still be played.
    """

    # -------------------------------------------------------------------------

    game = table_column.CharField(max_length=30)
    """
    The `name` of the game (see `components/`) that this puzzle is for.
    """

    date = table_column.DateField()
    """
    The day (in UTC) that this puzzle is played.
    """

    content = table_column.JSONField(default=dict)
    """
    What players are shown, such as questions or clues. The format depends on
    the game.
    """

    solution = table_column.JSONField(default=dict)
    """
    The answers, which must stay hidden until a player is done.
    """
