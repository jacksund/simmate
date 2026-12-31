from copy import deepcopy
from datetime import date, timedelta

from django.utils import timezone

from simmate.website.htmx.components import HtmxComponent

from ..models import Puzzle, PuzzleAttempt

GUESS_SCORES = [100, 85, 70, 55, 40, 25]
"""
The score for getting the answer on the first guess, second guess, and so on.
"""


class GameComponent(HtmxComponent):
    """
    Base component for a daily game. This loads the puzzle, saves the player's
    progress, and shows the results.

    Each game sets the attributes below, a `template_name`, and `make_puzzle`.
    It then adds an action method for each move that a player can make. These
    update `self.attempt` and then call `self._save_move()`.
    """

    name: str = None
    """
    Unique name of the game, which is used in URLs and in the database.
    """

    title: str = None

    description: str = None

    rules: str = None
    """
    A short explanation of how to play and how the game is scored.
    """

    icon: str = None

    script: str = None
    """
    Static path of a javascript file that the game needs, if any.
    """

    uses_ai: bool = False
    """
    Whether puzzles are written by the llm. These are only made ahead of time
    (see `schedules.py`), and never while a user waits on a page.
    """

    has_wins: bool = True
    """
    Whether the game can be won or lost. Otherwise, it only gives a score.
    """

    initial_state: dict = None
    """
    The `PuzzleAttempt.state` of a player that hasn't made a move yet.
    """

    # -------------------------------------------------------------------------

    @classmethod
    def make_puzzle(cls, date: date) -> tuple[dict, dict]:
        """
        Makes the `content` and `solution` of a day's puzzle. See the `Puzzle`
        table for what these are.
        """
        raise NotImplementedError

    @classmethod
    def create_puzzle(cls, date: date) -> Puzzle:
        """
        Makes the puzzle for a given day and saves it to the database.
        """
        content, solution = cls.make_puzzle(date)
        # another request may have made the same puzzle in the meantime
        puzzle, _ = Puzzle.objects.get_or_create(
            game=cls.name,
            date=date,
            defaults={"content": content, "solution": solution},
        )
        return puzzle

    @classmethod
    def get_puzzle(cls, date: date) -> Puzzle | None:
        """
        Grabs the puzzle for a given day, making it first if that doesn't need
        the llm. Gives None if the llm hasn't written it yet.
        """
        puzzle = Puzzle.objects.filter(game=cls.name, date=date).first()
        if not puzzle and not cls.uses_ai:
            puzzle = cls.create_puzzle(date)
        return puzzle

    @classmethod
    def get_ready_dates(cls, dates: list[date]) -> set[date]:
        """
        Filters dates to those with a playable puzzle. Puzzles that don't need
        the llm can be made for any date, but others must already exist.
        """
        if not cls.uses_ai:
            return set(dates)
        puzzles = Puzzle.objects.filter(game=cls.name, date__in=dates)
        return set(puzzles.values_list("date", flat=True))

    @classmethod
    def _get_recent_puzzles(cls) -> list[Puzzle]:
        """
        Grabs the latest puzzles, so that the llm can be told not to repeat them.
        """
        cutoff = timezone.now().date() - timedelta(days=Puzzle.archive_days)
        return list(
            Puzzle.objects.filter(game=cls.name, date__gte=cutoff).order_by("-date")
        )

    # -------------------------------------------------------------------------

    puzzle: Puzzle = None
    """
    The puzzle to play, which is set in the template tag.
    """

    # the default parser would turn guesses like "none" into python types
    post_data_mappings = {"guess": str}

    def mount(self):
        state = deepcopy(self.initial_state)
        if self.request.user.is_authenticated:
            self.attempt, _ = PuzzleAttempt.objects.get_or_create(
                puzzle=self.puzzle,
                user=self.request.user,
                defaults={"state": state},
            )
        else:
            self.attempt = PuzzleAttempt(puzzle=self.puzzle, state=state)

    def pre_parse(self):
        # the puzzle may also be open in another tab
        if self.attempt.pk:
            self.attempt.refresh_from_db()
            # the refresh drops this, and it would otherwise be queried again
            self.attempt.puzzle = self.puzzle

    def _save_move(self):
        """
        Saves the attempt after a move. Anonymous attempts are never saved.
        """
        if self.attempt.pk:
            self.attempt.save()
        self.form_data["guess"] = ""

    def get_context(self) -> dict:
        context = super().get_context()
        context.update(
            attempt=self.attempt,
            content=self.puzzle.content,
        )
        # the solution must never reach the page while the game is still going
        if self.attempt.is_complete:
            context["solution"] = self.puzzle.solution
            context["leaderboard"] = PuzzleAttempt.get_leaderboard(self.puzzle)
            if self.attempt.pk:
                context["stats"] = PuzzleAttempt.get_user_stats(
                    self.request.user, self.name
                )
        return context
