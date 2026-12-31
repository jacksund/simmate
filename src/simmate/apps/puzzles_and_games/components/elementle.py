import random
from datetime import date

from ..data.elements import ELEMENTS, find_element
from .base import GUESS_SCORES, GameComponent


class ElementleComponent(GameComponent):
    template_name = "puzzles_and_games/elementle.html"

    name = "elementle"
    title = "Elementle"
    description = "Guess the element in 6 tries using hints about its properties."
    rules = (
        "Type an element's name or symbol. Arrows show if the answer's value is "
        "higher or lower than your guess. Fewer guesses give a higher score."
    )
    icon = "bi-bullseye"

    # guesses are the symbols guessed so far
    initial_state = {"guesses": []}

    @classmethod
    def make_puzzle(cls, date: date) -> tuple[dict, dict]:
        # One shuffle covers 118 days, so that every element gets a turn
        symbols = [element["symbol"] for element in ELEMENTS]
        cycle, day = divmod(date.toordinal(), len(symbols))
        random.Random(f"{cls.name}-{cycle}").shuffle(symbols)
        return {}, {"symbol": symbols[day]}

    def submit_guess(self):
        attempt = self.attempt
        guesses = attempt.state["guesses"]
        if attempt.is_complete:
            return
        guess = find_element(self.form_data.get("guess"))
        if not guess:
            self.action_error = "That isn't an element. Try a name or symbol."
            return
        if guess["symbol"] in guesses:
            self.action_error = f"You already guessed {guess['name']}."
            return

        guesses.append(guess["symbol"])
        if guess["symbol"] == self.puzzle.solution["symbol"]:
            attempt.score = GUESS_SCORES[len(guesses) - 1]
            attempt.finish(is_won=True)
        elif len(guesses) == len(GUESS_SCORES):
            attempt.finish(is_won=False)
        self._save_move()

    def get_context(self) -> dict:
        context = super().get_context()
        answer = find_element(self.puzzle.solution["symbol"])
        guesses = [find_element(symbol) for symbol in self.attempt.state["guesses"]]
        context.update(
            elements=ELEMENTS,
            guesses=[
                {"element": guess, "hints": self._get_hints(guess, answer)}
                for guess in guesses
            ],
            guesses_left=len(GUESS_SCORES) - len(guesses),
        )
        if self.attempt.is_complete:
            context["answer"] = answer
        return context

    @staticmethod
    def _get_hints(guess: dict, answer: dict) -> list[dict]:
        """
        Compares each property of the guess to the answer.
        """
        hints = []
        for key in ["group", "period", "mass", "electronegativity", "block"]:
            if guess[key] is None or answer[key] is None:
                hint = "no data"
            elif guess[key] == answer[key]:
                hint = "match"
            elif key == "block":
                hint = "different"
            else:
                hint = "higher" if answer[key] > guess[key] else "lower"
            hints.append({"property": key, "value": guess[key], "hint": hint})
        return hints
