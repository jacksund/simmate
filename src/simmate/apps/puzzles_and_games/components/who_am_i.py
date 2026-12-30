from datetime import date

from ..ai import normalize_answer, write_who_am_i
from .base import GUESS_SCORES, GameComponent


class WhoamiComponent(GameComponent):
    template_name = "puzzles_and_games/who_am_i.html"

    name = "who-am-i"
    title = "Who Am I?"
    description = "Name the scientist, element, or compound from its clues."
    rules = (
        "Clues get easier as you go. A wrong guess (or a skip) shows the next "
        "clue, and fewer clues give a higher score."
    )
    icon = "bi-person-bounding-box"
    uses_ai = True

    # skipped clues are stored as an empty guess
    initial_state = {"guesses": []}

    @classmethod
    def make_puzzle(cls, date: date) -> tuple[dict, dict]:
        recent = [p.solution["answer"] for p in cls._get_recent_puzzles()]
        return write_who_am_i(recent)

    def submit_guess(self):
        guess = (self.form_data.get("guess") or "").strip()[:100]
        if not normalize_answer(guess):
            self.action_error = "Type a guess, or skip to the next clue."
            return
        self._add_guess(guess)

    def skip_clue(self):
        self._add_guess("")

    def _add_guess(self, guess: str):
        attempt = self.attempt
        if attempt.is_complete:
            return

        guesses = attempt.state["guesses"]
        guesses.append(guess)
        solution = self.puzzle.solution
        accepted = [solution["answer"], *solution["aliases"]]
        if guess and normalize_answer(guess) in map(normalize_answer, accepted):
            attempt.score = GUESS_SCORES[len(guesses) - 1]
            attempt.finish(is_won=True)
        elif len(guesses) == len(self.puzzle.content["clues"]):
            attempt.finish(is_won=False)
        self._save_move()

    def get_context(self) -> dict:
        context = super().get_context()
        clues = self.puzzle.content["clues"]
        guesses = self.attempt.state["guesses"]
        # Each guess shows one more clue, and the rest are shown at the end. A
        # clue's guess is None if it is still open, and empty if it was skipped
        nshown = len(clues) if self.attempt.is_complete else len(guesses) + 1
        context["clues"] = [
            {
                "text": clue,
                "guess": guesses[i] if i < len(guesses) else None,
            }
            for i, clue in enumerate(clues[:nshown])
        ]
        return context
