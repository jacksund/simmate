import datetime
import random

import pytest

from simmate.apps.puzzles_and_games.ai import trivia, who_am_i, write_trivia
from simmate.apps.puzzles_and_games.ai.crossword import MAX_SIZE, build_crossword
from simmate.apps.puzzles_and_games.components import GAMES
from simmate.apps.puzzles_and_games.data.elements import ELEMENTS, find_element
from simmate.apps.puzzles_and_games.models import Puzzle, PuzzleAttempt


def guess(component, text):
    component.action_error = ""
    component.form_data["guess"] = text
    component.submit_guess()


def test_elements():
    assert [e["number"] for e in ELEMENTS] == list(range(1, 119))
    assert find_element(" sodium ")["symbol"] == find_element("NA")["symbol"] == "Na"
    assert find_element("Aluminium")["symbol"] == "Al"
    assert find_element("He")["electronegativity"] is None
    assert find_element("kryptonite") is None and find_element(None) is None


def test_data_puzzles_are_repeatable():
    date = datetime.date(2026, 12, 30)
    for game in GAMES.values():
        if not game.uses_ai:
            assert game.make_puzzle(date) == game.make_puzzle(date)


def test_elementle(start_game):
    game = start_game("elementle")
    game.puzzle.solution = {"symbol": "Fe"}
    guess(game, "helium")
    hints = {
        h["property"]: h["hint"] for h in game.get_context()["guesses"][0]["hints"]
    }
    assert hints == {
        "group": "lower",
        "period": "higher",
        "mass": "higher",
        "electronegativity": "no data",
        "block": "different",
    }

    # invalid guesses don't count
    for text in ["kryptonite", "", None, "He"]:
        guess(game, text)
        assert game.action_error and len(game.attempt.state["guesses"]) == 1

    guess(game, "fe")
    assert game.attempt.is_won and game.attempt.score == 85

    game = start_game("elementle")
    game.puzzle.solution = {"symbol": "Fe"}
    for text in ["H", "He", "Li", "Be", "B", "C", "Fe"]:
        guess(game, text)
    assert game.attempt.is_complete and not game.attempt.is_won
    assert game.attempt.score == 0


def test_periodic_table_fill(start_game):
    game = start_game("periodic-table-fill")
    number = game.selected_number
    for symbol in game.puzzle.solution.values():
        guess(game, symbol)
    assert game.attempt.is_won and game.attempt.score == 100

    game = start_game("periodic-table-fill")
    guess(game, "kryptonite")
    assert game.action_error and game.selected_number == number
    solution = game.puzzle.solution
    wrong = next(e["symbol"] for e in ELEMENTS if e["symbol"] not in solution.values())
    guess(game, wrong)
    assert game.selected_number != number
    game.select_cell(number)
    guess(game, solution[str(number)])
    assert game.action_error and game.attempt.score == 0
    game._select_next()
    while not game.attempt.is_complete:
        guess(game, wrong)
    assert not game.attempt.is_won


def test_higher_or_lower(start_game):
    game = start_game("higher-or-lower")
    answers = [
        "left" if v["left"] > v["right"] else "right"
        for v in game.puzzle.solution["values"]
    ]
    for index, answer in enumerate(answers):
        game.submit_pick(index, answer)
        game.submit_pick(index, answer)  # a double-click
    assert game.attempt.is_won and game.attempt.score == 100

    game = start_game("higher-or-lower")
    game.submit_pick(0, answers[0])
    game.submit_pick(1, "left" if answers[1] == "right" else "right")
    game.submit_pick(2, answers[2])
    assert game.attempt.is_complete and not game.attempt.is_won
    assert game.attempt.score == 10


def test_daily_trivia(ai_puzzles, start_game):
    game = start_game("daily-trivia")
    for index, pick in enumerate([2, 2, 2, 0, 0]):
        assert len(game.get_context()["results"]) == index
        game.submit_pick(index, pick)
        game.submit_pick(index, pick)  # a double-click
    assert game.attempt.is_won and game.attempt.score == 60


def test_who_am_i(ai_puzzles, start_game):
    game = start_game("who-am-i")
    game.skip_clue()
    guess(game, "Bohr")
    guess(game, " ")
    assert game.action_error and len(game.get_context()["clues"]) == 3
    guess(game, " hidden-secret ")
    assert game.attempt.is_won and game.attempt.score == 70

    game = start_game("who-am-i")
    for _ in range(6):
        game.skip_clue()
    assert game.attempt.is_complete and not game.attempt.is_won


def test_mini_crossword(ai_puzzles, start_game):
    game = start_game("mini-crossword")
    letters = game.puzzle.solution["letters"]
    cell = next(iter(letters))

    # one wrong letter only costs points once
    game.post_data = {f"cell-{cell}": "z"}
    game.check_letters()
    game.check_letters()
    assert game.action_error and game.attempt.score == 95
    wrong = [c for row in game.get_context()["rows"] for c in row if c["is_wrong"]]
    assert len(wrong) == 1 and wrong[0]["letter"] == "Z"

    game.post_data = {f"cell-{c}": letter for c, letter in letters.items()}
    game.check_letters()
    assert game.attempt.is_won and game.attempt.score == 95

    game = start_game("mini-crossword")
    game.give_up()
    assert game.attempt.is_complete and not game.attempt.is_won
    assert game.attempt.score == 0


def test_progress_is_saved(user, start_game):
    first_tab, second_tab = [start_game("elementle", user) for _ in range(2)]
    guess(first_tab, first_tab.puzzle.solution["symbol"])
    assert PuzzleAttempt.objects.get(user=user).is_won

    # the game is over in every tab
    second_tab.pre_parse()
    guess(second_tab, "H")
    assert len(PuzzleAttempt.objects.get(user=user).state["guesses"]) == 1

    # the next player starts from scratch, and anonymous ones are not saved
    assert start_game("elementle").attempt.state == {"guesses": []}
    assert PuzzleAttempt.objects.count() == 1


def test_crossword_layout(ai_puzzles):
    puzzle = Puzzle.objects.get(game="mini-crossword")
    content, solution = puzzle.content, puzzle.solution
    letters = solution["letters"]

    # every entry must spell its word, and all cells must be connected
    for entry in content["entries"]:
        step = (0, 1) if entry["direction"] == "across" else (1, 0)
        word = "".join(
            letters[f"{entry['row'] + step[0] * i}-{entry['column'] + step[1] * i}"]
            for i in range(entry["length"])
        )
        assert word in solution["words"]
    cells = {tuple(map(int, key.split("-"))) for key in letters}
    found, to_visit = set(), [next(iter(cells))]
    while to_visit:
        row, column = to_visit.pop()
        if (row, column) in cells and (row, column) not in found:
            found.add((row, column))
            to_visit += [(row + 1, column), (row - 1, column)]
            to_visit += [(row, column + 1), (row, column - 1)]
    assert found == cells
    assert len(content["grid"]) <= MAX_SIZE and len(content["grid"][0]) <= MAX_SIZE

    # every run of letters must be one of the words
    for is_row in [True, False]:
        for i in range(MAX_SIZE):
            line = "".join(
                letters.get(f"{i}-{j}" if is_row else f"{j}-{i}", " ")
                for j in range(MAX_SIZE)
            )
            assert all(w in solution["words"] for w in line.split() if len(w) > 1)

    with pytest.raises(ValueError):
        build_crossword("Too few", {"AAA": "clue", "BBB": "clue"})


def test_trivia_fact_check(monkeypatch):
    random.seed(0)
    questions = [
        {
            "question": f"Question {i}",
            "correct_answer": "right",
            "wrong_answers": ["a", "b", "c"],
            "explanation": "because",
        }
        for i in range(8)
    ]
    nbad = 2

    def ask_llm(prompt, schema):
        if schema is trivia.QUESTIONS_SCHEMA:
            return {"questions": questions}
        asked = trivia.json.loads(prompt[prompt.index("[") :])
        answers = [question["options"].index("right") for question in asked]
        return {"answers": [-1] * nbad + answers[nbad:]}

    monkeypatch.setattr(trivia, "ask_llm", ask_llm)
    content, solution = write_trivia([])
    asked = [question["question"] for question in content["questions"]]
    assert asked == [f"Question {i}" for i in range(2, 7)]
    for question, answer in zip(content["questions"], solution["answers"]):
        assert question["options"][answer["index"]] == "right"

    nbad = 4
    with pytest.raises(ValueError):
        write_trivia([])


def test_who_am_i_draft_checks(monkeypatch):
    draft = {
        "answer": "Marie Curie",
        "aliases": ["Curie"],
        "clues": [f"I am clue {i}" for i in range(6)],
        "fun_fact": "fact",
    }
    monkeypatch.setattr(who_am_i, "ask_llm", lambda prompt, schema: draft)
    content, solution = who_am_i.write_who_am_i([])
    assert solution["answer"] == "Marie Curie" and len(content["clues"]) == 6

    draft["clues"][5] = "The curie unit is named after me"
    with pytest.raises(ValueError, match="gives away"):
        who_am_i.write_who_am_i([])
