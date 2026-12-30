import random
from datetime import date

from ..data.elements import ELEMENTS, find_element
from .base import GameComponent


class PeriodicTableFillComponent(GameComponent):
    template_name = "puzzles_and_games/periodic_table_fill.html"

    name = "periodic-table-fill"
    title = "Periodic Table Fill"
    description = "Fill in the missing elements. The theme changes every day."
    rules = (
        "Select a blank cell, then type the element's name or symbol. You get "
        "one try per cell, and your score is the percent you get right (80% "
        "or more is a win)."
    )
    icon = "bi-grid-3x3-gap"

    # guesses map an atomic number (as a string) to the symbol guessed
    initial_state = {"guesses": {}}

    themes = {
        "The s-block": lambda e: e["block"] == "s",
        "The p-block": lambda e: e["block"] == "p",
        "The d-block": lambda e: e["block"] == "d",
        "The f-block": lambda e: e["block"] == "f",
        "The first four periods": lambda e: e["period"] <= 4,
        "The heavyweights": lambda e: e["period"] >= 6,
        "Anything goes": lambda e: True,
    }
    """
    Each daily theme and which elements it can blank out.
    """

    selected_number: int = None
    """
    The atomic number of the blank cell being filled in.
    """

    @classmethod
    def make_puzzle(cls, date: date) -> tuple[dict, dict]:
        rng = random.Random(f"{cls.name}-{date}")
        theme = rng.choice(list(cls.themes))
        options = [e for e in ELEMENTS if cls.themes[theme](e)]
        blanks = rng.sample(options, min(20, len(options)))
        blanks.sort(key=lambda e: e["number"])
        # JSON only allows strings as keys
        return {"theme": theme}, {str(e["number"]): e["symbol"] for e in blanks}

    def mount(self):
        super().mount()
        self._select_next()

    def select_cell(self, number: int):
        self.selected_number = number

    def submit_guess(self):
        attempt = self.attempt
        solution = self.puzzle.solution
        guesses = attempt.state["guesses"]
        number = str(self.selected_number)
        if attempt.is_complete:
            return
        if number not in solution or number in guesses:
            self.action_error = "Select one of the blank cells first."
            return
        guess = find_element(self.form_data.get("guess"))
        if not guess:
            self.action_error = "That isn't an element. Try a name or symbol."
            return

        guesses[number] = guess["symbol"]
        ncorrect = sum(solution[n] == symbol for n, symbol in guesses.items())
        attempt.score = round(100 * ncorrect / len(solution))
        if len(guesses) == len(solution):
            attempt.finish(is_won=attempt.score >= 80)
        self._save_move()
        self._select_next()

    def _select_next(self):
        """
        Moves to the next blank cell, going back to the start after the last one.
        """
        guesses = self.attempt.state["guesses"]
        blanks = sorted(int(n) for n in self.puzzle.solution if n not in guesses)
        later = [n for n in blanks if n > (self.selected_number or 0)]
        self.selected_number = next(iter(later or blanks), None)

    def get_context(self) -> dict:
        context = super().get_context()
        solution = self.puzzle.solution
        guesses = self.attempt.state["guesses"]
        cells = []
        for element in ELEMENTS:
            number = element["number"]
            # the lanthanides and actinides go in two rows below the table
            if 57 <= number <= 71:
                row, column = 9, number - 57 + 3
            elif 89 <= number <= 103:
                row, column = 10, number - 89 + 3
            else:
                row, column = element["period"], element["group"]

            if str(number) not in solution:
                status = "given"
            elif str(number) not in guesses:
                status = "blank"
            elif guesses[str(number)] == element["symbol"]:
                status = "correct"
            else:
                status = "wrong"
            cells.append(
                {
                    "number": number,
                    "symbol": element["symbol"] if status != "blank" else "?",
                    "block": element["block"],
                    "row": row,
                    "column": column,
                    "status": status,
                    "select_kwargs": {"number": number},
                }
            )
        context.update(cells=cells, nleft=len(solution) - len(guesses))
        return context
