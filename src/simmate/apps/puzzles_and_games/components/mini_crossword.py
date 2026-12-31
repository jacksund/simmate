from datetime import date

from django.http import HttpResponse

from ..ai import write_crossword
from .base import GameComponent


class MiniCrosswordComponent(GameComponent):
    template_name = "puzzles_and_games/mini_crossword.html"

    name = "mini-crossword"
    title = "Mini Crossword"
    description = "A small crossword with a new science theme every day."
    rules = (
        "Use the arrow keys to move, and space to switch direction. Each wrong "
        "letter found by a check costs 5 points."
    )
    icon = "bi-grid-3x3"
    script = "puzzles_and_games/crossword.js"
    uses_ai = True

    size = "mini"
    """
    One of the crossword `SIZES`.
    """

    # `letters` maps each cell ("row-column") to the letter typed in, and
    # `wrong_letters` has every "row-column-letter" that a check found
    initial_state = {"letters": {}, "wrong_letters": []}

    @classmethod
    def make_puzzle(cls, date: date) -> tuple[dict, dict]:
        recent = [
            word
            for puzzle in cls._get_recent_puzzles()
            for word in puzzle.solution["words"]
        ]
        return write_crossword(recent, cls.size)

    def save_letters(self) -> HttpResponse:
        if not self.attempt.is_complete:
            self._read_letters()
            self._save_move()
        # this runs in the background while typing, so nothing is re-rendered
        return HttpResponse(status=204)

    def _read_letters(self):
        """
        Updates the attempt with the letters that are typed into the grid.
        """
        # the grid's inputs are named like "cell-0-4"
        self.attempt.state["letters"] = {
            cell: str(self.post_data[f"cell-{cell}"])[0].upper()
            for cell in self.puzzle.solution["letters"]
            if self.post_data.get(f"cell-{cell}")
        }

    def check_letters(self):
        attempt = self.attempt
        if attempt.is_complete:
            return
        self._read_letters()

        letters = attempt.state["letters"]
        answers = self.puzzle.solution["letters"]
        wrong_letters = [
            f"{cell}-{letter}"
            for cell, letter in letters.items()
            if letter != answers[cell]
        ]
        # checking the same wrong letter twice only costs points once
        attempt.state["wrong_letters"] = sorted(
            {*attempt.state["wrong_letters"], *wrong_letters}
        )
        attempt.score = max(0, 100 - 5 * len(attempt.state["wrong_letters"]))
        if letters == answers:
            attempt.finish(is_won=True)
        elif wrong_letters:
            self.action_error = "Some letters are wrong. They are marked in red."
        else:
            self.action_message = "Everything is right so far!"
        self._save_move()

    def give_up(self):
        if self.attempt.is_complete:
            return
        self.attempt.state["letters"] = self.puzzle.solution["letters"]
        self.attempt.score = 0
        self.attempt.finish(is_won=False)
        self._save_move()

    def get_context(self) -> dict:
        context = super().get_context()
        letters = self.attempt.state["letters"]
        wrong_letters = self.attempt.state["wrong_letters"]
        rows = []
        for r, row in enumerate(self.puzzle.content["grid"]):
            cells = []
            for c, number in enumerate(row):
                letter = letters.get(f"{r}-{c}", "")
                cells.append(
                    {
                        "row": r,
                        "column": c,
                        "number": number,
                        "letter": letter,
                        "is_wrong": f"{r}-{c}-{letter}" in wrong_letters,
                    }
                )
            rows.append(cells)
        entries = self.puzzle.content["entries"]
        context.update(
            rows=rows,
            ncolumns=len(rows[0]),
            clue_lists=[
                (title, [e for e in entries if e["direction"] == title.lower()])
                for title in ["Across", "Down"]
            ],
        )
        return context
