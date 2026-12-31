import random
from datetime import date

from ..data.elements import ELEMENTS
from .base import GameComponent


class HigherOrLowerComponent(GameComponent):
    template_name = "puzzles_and_games/higher_or_lower.html"

    name = "higher-or-lower"
    title = "Higher or Lower"
    description = "Pick the element with the higher value, up to 10 in a row."
    rules = (
        "Pick which element has the higher value. Each correct pick is worth 10 "
        "points, and the game ends at your first miss."
    )
    icon = "bi-arrow-down-up"

    # picks are "left" or "right" for each pair
    initial_state = {"picks": []}

    properties = {
        "density": ("density as a solid", "kg/m3"),
        "melting_point": ("melting point", "K"),
        "boiling_point": ("boiling point", "K"),
        "electronegativity": ("electronegativity", ""),
        "price": ("price per kilogram", "USD"),
    }
    """
    The label and units of each property that can be asked about.
    """

    @classmethod
    def make_puzzle(cls, date: date) -> tuple[dict, dict]:
        rng = random.Random(f"{cls.name}-{date}")
        pairs, values, used = [], [], set()
        while len(pairs) < 10:
            key = rng.choice(list(cls.properties))
            left, right = rng.sample([e for e in ELEMENTS if e[key]], 2)
            question = (key, frozenset([left["symbol"], right["symbol"]]))
            low, high = sorted([left[key], right[key]])
            # skip repeats, and values so close that it would be a coin flip
            if question in used or high / low < 1.1:
                continue
            used.add(question)
            label, units = cls.properties[key]
            pairs.append(
                {
                    "label": label,
                    "units": units,
                    "left": {"symbol": left["symbol"], "name": left["name"]},
                    "right": {"symbol": right["symbol"], "name": right["name"]},
                }
            )
            values.append({"left": left[key], "right": right[key]})
        return {"pairs": pairs}, {"values": values}

    def submit_pick(self, index: int, pick: str):
        attempt = self.attempt
        picks = attempt.state["picks"]
        # a double-click would otherwise also answer the next question
        if attempt.is_complete or index != len(picks):
            return

        picks.append(pick)
        is_correct = self._is_correct(index)
        if is_correct:
            attempt.score += 10
        if not is_correct or len(picks) == len(self.puzzle.content["pairs"]):
            attempt.finish(is_won=is_correct)
        self._save_move()

    def _is_correct(self, index: int) -> bool:
        values = self.puzzle.solution["values"][index]
        return values[self.attempt.state["picks"][index]] == max(values.values())

    def get_context(self) -> dict:
        context = super().get_context()
        pairs = self.puzzle.content["pairs"]
        index = len(self.attempt.state["picks"])
        if index:
            context["last_pair"] = pairs[index - 1]
            context["last_values"] = self.puzzle.solution["values"][index - 1]
            context["last_is_correct"] = self._is_correct(index - 1)
        if not self.attempt.is_complete:
            context["index"] = index
            context["pair"] = pairs[index]
            context["sides"] = [
                (pairs[index][side], {"index": index, "pick": side})
                for side in ["left", "right"]
            ]
        return context
