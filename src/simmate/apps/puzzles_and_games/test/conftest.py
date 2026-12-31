import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.utils import timezone

from simmate.apps.puzzles_and_games import data
from simmate.apps.puzzles_and_games.ai.crossword import build_crossword
from simmate.apps.puzzles_and_games.components import GAMES
from simmate.apps.puzzles_and_games.models import Puzzle

LAB_WORDS = [
    "BEAKER",
    "FLASK",
    "PIPETTE",
    "BURETTE",
    "FUNNEL",
    "STIRRER",
    "TONGS",
    "SCALE",
    "OVEN",
    "VIAL",
    "CONDENSER",
    "FILTER",
    "GLOVES",
    "GOGGLES",
    "HOOD",
    "BURNER",
    "CRUCIBLE",
    "DROPPER",
    "TUBE",
    "CLAMP",
    "STAND",
    "RING",
    "STIR",
    "HEAT",
    "TEST",
    "LASER",
    "LENS",
    "SENSOR",
    "TIMER",
    "RACK",
    "SINK",
    "ACID",
    "BASE",
    "SALT",
    "NOTES",
    "TRAP",
    "PUMP",
    "LATEX",
    "METER",
    "DISH",
]


@pytest.fixture
def user(client, db) -> User:
    user = User.objects.create(username="player")
    client.force_login(user)
    return user


@pytest.fixture(scope="session")
def lab_crossword() -> tuple[dict, dict]:
    # only made once because it is slow. Few layouts have enough words, so a low
    # `ntries` would make the tests flaky.
    return build_crossword("Lab", {word: "a clue" for word in LAB_WORDS}, ntries=800)


@pytest.fixture
def ai_puzzles(db, lab_crossword):
    """
    Today's puzzles for the games that normally need an llm.
    """
    samples_dir = Path(data.__file__).parent / "samples"
    midi_sample = json.loads((samples_dir / "midi-crossword.json").read_text())
    puzzles = {
        "mini-crossword": lab_crossword,
        "midi-crossword": (midi_sample["content"], midi_sample["solution"]),
        "daily-trivia": (
            {"questions": [{"question": "Q?", "options": list("abcd")}] * 5},
            {"answers": [{"index": 2, "explanation": "HIDDEN-SECRET"}] * 5},
        ),
        "who-am-i": (
            {"category": "scientist", "clues": [f"CLUE-{i}" for i in range(6)]},
            {
                "answer": "Hidden Secret",
                "aliases": ["Secret"],
                "fun_fact": "HIDDEN-SECRET",
            },
        ),
    }
    for game, (content, solution) in puzzles.items():
        Puzzle.objects.create(
            game=game,
            date=timezone.now().date(),
            content=content,
            solution=solution,
        )


@pytest.fixture
def start_game(db):
    """
    Gives a function that opens today's puzzle, as if a page was just loaded.
    """

    def _start_game(name: str, user: User = None):
        game = GAMES[name]
        puzzle = game.get_puzzle(timezone.now().date())
        request = SimpleNamespace(user=user or AnonymousUser())
        return game(SimpleNamespace(request=request), puzzle=puzzle)

    return _start_game
