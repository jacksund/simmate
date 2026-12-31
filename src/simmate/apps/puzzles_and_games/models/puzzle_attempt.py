from collections import defaultdict
from datetime import timedelta

from django.contrib.auth.models import User
from django.db.models import DurationField, ExpressionWrapper, F
from django.utils import timezone

from simmate.database.core import DatabaseTable, table_column

from .puzzle import Puzzle


class PuzzleAttempt(DatabaseTable):
    class Meta:
        db_table = "puzzles_and_games__puzzle_attempts"
        constraints = [
            table_column.UniqueConstraint(
                fields=["puzzle", "user"],
                name="unique_attempt_per_user",
            )
        ]

    # -------------------------------------------------------------------------

    puzzle = table_column.ForeignKey(
        Puzzle,
        on_delete=table_column.CASCADE,
        related_name="attempts",
    )
    """
    The puzzle being played.
    """

    user = table_column.ForeignKey(
        User,
        on_delete=table_column.CASCADE,
        related_name="puzzle_attempts",
    )
    """
    The player. Attempts by anonymous visitors are never saved.
    """

    state = table_column.JSONField(default=dict)
    """
    The player's moves so far. The format depends on the game.
    """

    score = table_column.IntegerField(default=0)
    """
    The score so far, from 0 to 100.
    """

    is_won = table_column.BooleanField(default=False)
    """
    Whether the player met the game's goal, such as finding the answer. This is
    always False for games that only give a score.
    """

    is_on_time = table_column.BooleanField(default=False)
    """
    Whether the game was finished on the same day as the puzzle. Only these
    count toward streaks and leaderboards.
    """

    started_at = table_column.DateTimeField(default=timezone.now)
    """
    When the player first opened the puzzle.
    """

    finished_at = table_column.DateTimeField(blank=True, null=True)
    """
    When the game ended (won or lost). This is empty while it is still going.
    """

    # -------------------------------------------------------------------------

    def finish(self, is_won: bool):
        """
        Ends the game. This does not save to the database.
        """
        self.is_won = is_won
        self.finished_at = timezone.now()
        self.is_on_time = self.finished_at.date() == self.puzzle.date

    @property
    def is_complete(self) -> bool:
        """
        Whether the game is over (won or lost).
        """
        return self.finished_at is not None

    @property
    def time_taken(self) -> str:
        """
        The time between opening and finishing the puzzle (e.g. "2:05"). This
        only works once the game is over.
        """
        seconds = int((self.finished_at - self.started_at).total_seconds())
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours}:{minutes:02}:{seconds:02}"
        return f"{minutes}:{seconds:02}"

    # -------------------------------------------------------------------------

    @classmethod
    def get_leaderboard(cls, puzzle: Puzzle) -> list["PuzzleAttempt"]:
        """
        The 10 best attempts that were finished on the day of the puzzle. Ties
        go to the faster player.
        """
        return list(
            cls.objects.filter(puzzle=puzzle, is_on_time=True)
            .select_related("user")
            .annotate(
                duration=ExpressionWrapper(
                    F("finished_at") - F("started_at"),
                    output_field=DurationField(),
                )
            )
            .order_by("-score", "duration", "id")[:10]
        )

    @classmethod
    def get_user_stats(cls, user: User, game: str) -> dict:
        """
        Summarizes a user's results in one game, not counting puzzles from the
        archive. See `_summarize` for what is included.
        """
        results = cls.objects.filter(user=user, is_on_time=True, puzzle__game=game)
        return cls._summarize(
            list(results.values_list("puzzle__date", "score", "is_won"))
        )

    @classmethod
    def get_all_user_stats(cls, user: User) -> tuple[dict, dict[str, dict]]:
        """
        Summarizes a user's results in every game with a single query.

        Returns:
            The stats of all games together (where any game keeps the streak
            going), and then the stats of each game that was played by its name.
        """
        all_results, game_results = [], defaultdict(list)
        for game, *result in cls.objects.filter(user=user, is_on_time=True).values_list(
            "puzzle__game", "puzzle__date", "score", "is_won"
        ):
            all_results.append(result)
            game_results[game].append(result)
        return cls._summarize(all_results), {
            game: cls._summarize(results) for game, results in game_results.items()
        }

    @staticmethod
    def _summarize(results: list[tuple]) -> dict:
        """
        Summarizes the (date, score, is_won) of each finished game.

        Returns:
            The `streak` and `best_streak` (in days), and the number of games
            `played`, number `won`, `best_score`, and `average_score`.
        """
        # count consecutive days, keeping the longest run
        dates = sorted({date for date, _, _ in results})
        run, best_streak, last_date = 0, 0, None
        for date in dates:
            is_next_day = last_date and date - last_date == timedelta(days=1)
            run = run + 1 if is_next_day else 1
            best_streak = max(best_streak, run)
            last_date = date
        # today's puzzle may not be done yet, which doesn't end a streak
        yesterday = timezone.now().date() - timedelta(days=1)
        is_active = last_date and last_date >= yesterday

        scores = [score for _, score, _ in results]
        return {
            "streak": run if is_active else 0,
            "best_streak": best_streak,
            "played": len(results),
            "won": sum(is_won for _, _, is_won in results),
            "best_score": max(scores, default=0),
            "average_score": round(sum(scores) / len(scores)) if scores else 0,
        }
