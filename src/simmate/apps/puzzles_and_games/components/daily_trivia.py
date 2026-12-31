from datetime import date

from ..ai import write_trivia
from .base import GameComponent


class DailyTriviaComponent(GameComponent):
    template_name = "puzzles_and_games/daily_trivia.html"

    name = "daily-trivia"
    title = "Daily Trivia"
    description = "Five science questions, with an explanation after each one."
    rules = "Each correct answer is worth 20 points. Get at least 3 right to win."
    icon = "bi-patch-question"
    uses_ai = True

    # picks are the index of the option chosen for each question
    initial_state = {"picks": []}

    @classmethod
    def make_puzzle(cls, date: date) -> tuple[dict, dict]:
        recent = [
            question["question"]
            for puzzle in cls._get_recent_puzzles()
            for question in puzzle.content["questions"]
        ]
        return write_trivia(recent)

    def submit_pick(self, index: int, pick: int):
        attempt = self.attempt
        picks = attempt.state["picks"]
        # a double-click would otherwise also answer the next question
        if attempt.is_complete or index != len(picks):
            return

        picks.append(pick)
        if pick == self.puzzle.solution["answers"][index]["index"]:
            attempt.score += 20
        if len(picks) == len(self.puzzle.content["questions"]):
            attempt.finish(is_won=attempt.score >= 60)
        self._save_move()

    def get_context(self) -> dict:
        context = super().get_context()
        questions = self.puzzle.content["questions"]
        answers = self.puzzle.solution["answers"]
        picks = self.attempt.state["picks"]
        # zip stops at the last pick, so later answers stay hidden
        context["results"] = [
            {
                "question": question["question"],
                "pick": question["options"][pick],
                "answer": question["options"][answer["index"]],
                "explanation": answer["explanation"],
                "is_correct": pick == answer["index"],
            }
            for pick, question, answer in zip(picks, questions, answers)
        ]
        if not self.attempt.is_complete:
            context["index"] = len(picks)
            context["question"] = questions[len(picks)]
        return context
