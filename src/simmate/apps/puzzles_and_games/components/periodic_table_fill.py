import random
from datetime import date

from ..data.elements import ELEMENTS, find_element, find_similar_elements
from .base import GameComponent


class PeriodicTableFillComponent(GameComponent):
    template_name = "puzzles_and_games/periodic_table_fill.html"

    name = "periodic-table-fill"
    title = "Periodic Table Fill"
    description = "Fill in the missing elements. The theme changes every day."
    rules = (
        "Select a highlighted cell, then type the element's name or symbol. "
        "Small typos are okay. You get one try per cell, and your score is the "
        "percent you get right."
    )
    icon = "bi-grid-3x3-gap"

    has_wins = False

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
    The atomic number of the blank cell being filled in. This is None until the
    player picks their first cell, and then moves on after each guess.
    """

    @classmethod
    def make_puzzle(cls, date: date) -> tuple[dict, dict]:
        rng = random.Random(f"{cls.name}-{date}")
        theme = rng.choice(list(cls.themes))
        options = [e for e in ELEMENTS if cls.themes[theme](e)]
        blanks = rng.sample(options, 10)
        blanks.sort(key=lambda e: e["number"])
        # JSON only allows strings as keys
        return {"theme": theme}, {str(e["number"]): e["symbol"] for e in blanks}

    suggestions: list[dict] = None
    """
    The elements to pick from when the last guess could be more than one of them.
    """

    def mount(self):
        super().mount()
        self.suggestions = []

    def select_cell(self, number: int):
        self.selected_number = number
        self.suggestions = []

    def submit_guess(self):
        self.suggestions = []
        text = (self.form_data.get("guess") or "").strip()
        guess = find_element(text)
        if not guess:
            # this never looks at the solution, so it can't hint at the answer
            matches = find_similar_elements(text)
            if len(matches) > 1:
                self.suggestions = matches
                return
            if not matches:
                self.action_error = (
                    f'"{text}" isn\'t an element. Check the spelling and try '
                    "again, this didn't use up your try."
                    if text
                    else "Type an element's name or symbol first."
                )
                return
            guess = matches[0]
            self.action_message = f'Read "{text}" as {guess["name"]}.'
        self._record_guess(guess["symbol"])

    def confirm_guess(self, number: int):
        """
        Guesses one of the suggested elements.
        """
        for element in self.suggestions:
            if element["number"] == number:
                self._record_guess(element["symbol"])
                return

    def _record_guess(self, symbol: str):
        """
        Uses up the try for the selected cell.
        """
        attempt = self.attempt
        solution = self.puzzle.solution
        guesses = attempt.state["guesses"]
        number = str(self.selected_number)
        if attempt.is_complete:
            return
        if number not in solution or number in guesses:
            self.action_error = "Select one of the blank cells first."
            return

        guesses[number] = symbol
        self.suggestions = []
        ncorrect = sum(solution[n] == guess for n, guess in guesses.items())
        attempt.score = round(100 * ncorrect / len(solution))
        if len(guesses) == len(solution):
            attempt.finish(is_won=False)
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
        # the lanthanides and actinides go in two rows below the table, and gaps
        # are left as None
        rows = [[None] * 18 for _ in range(9)]
        rows[5][2] = {"status": "range", "number": "57-71", "category": "lanthanide"}
        rows[6][2] = {"status": "range", "number": "89-103", "category": "actinide"}
        for element in ELEMENTS:
            number = element["number"]
            if 57 <= number <= 71:
                row, column = 7, number - 57 + 2
            elif 89 <= number <= 103:
                row, column = 8, number - 89 + 2
            else:
                row, column = element["period"] - 1, element["group"] - 1

            if str(number) in solution and str(number) not in guesses:
                # nothing here can hint at the answer
                rows[row][column] = {
                    "status": "blank",
                    "number": number,
                    "select_kwargs": {"number": number},
                }
                continue

            if str(number) not in solution:
                status = "given"
            elif guesses[str(number)] == element["symbol"]:
                status = "correct"
            else:
                status = "wrong"
            rows[row][column] = {
                "status": status,
                "number": number,
                "symbol": element["symbol"],
                "name": element["name"],
                "category": element["category"],
            }
        ncorrect = sum(solution[n] == guess for n, guess in guesses.items())
        context.update(
            rows=rows,
            nleft=len(solution) - len(guesses),
            ncorrect=ncorrect,
            nwrong=len(guesses) - ncorrect,
            suggestions=[
                {"name": e["name"], "kwargs": {"number": e["number"]}}
                for e in self.suggestions
            ],
        )
        return context
