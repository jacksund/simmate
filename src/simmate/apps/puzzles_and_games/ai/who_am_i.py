import json
import random
import re

from simmate.apps.chatbot.utils import ask_llm

CATEGORIES = ["scientist", "element", "compound", "material", "lab equipment"]

INSTRUCTIONS = """
Write a "Who am I?" puzzle for a daily science game played by chemists and
materials scientists. The answer must be a well-known {category}.

- Write exactly 6 clues in the first person, going from very hard to easy. Most
  scientists should get it by the last clue.
- Every clue must be a well-established fact, under 200 characters.
- Never use the answer, its symbol, or its formula in a clue.
- List every other name that should be accepted, such as a last name, symbol,
  formula, or common synonym.
- Do not use any of these recent answers: {recent}
"""

SCHEMA = {
    "title": "who_am_i",
    "description": "A guessing game with one answer and six clues.",
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "aliases": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Other names for the answer that are also correct.",
        },
        "clues": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Exactly six clues, from hardest to easiest.",
        },
        "fun_fact": {
            "type": "string",
            "description": "One sentence about the answer, shown at the end.",
        },
    },
    "required": ["answer", "aliases", "clues", "fun_fact"],
}

NCLUES = 6


def normalize_answer(text: str) -> str:
    """
    Drops letter case, spaces, and punctuation so that answers like
    "Marie Curie" and "marie-curie" match.
    """
    text = re.sub(r"^(the|a|an)\s+", "", text.strip().lower())
    return re.sub(r"[\W_]+", "", text)


def write_who_am_i(recent: list[str]) -> tuple[dict, dict]:
    """
    Has the llm pick an answer and write its clues.

    Args:
        recent: The answers of recent puzzles, which should not be repeated.

    Returns:
        The content and solution of a "Who Am I?" puzzle.

    Raises:
        ValueError: if the llm's response can't be used.
    """
    category = random.choice(CATEGORIES)
    draft = ask_llm(
        INSTRUCTIONS.format(category=category, recent=json.dumps(recent)),
        SCHEMA,
    )
    answer = normalize_answer(draft["answer"])
    if not answer or answer in map(normalize_answer, recent):
        raise ValueError(f"The answer '{draft['answer']}' is empty or a repeat")
    if len(draft["clues"]) != NCLUES:
        raise ValueError(f"Expected {NCLUES} clues but got {len(draft['clues'])}")
    # Short names (e.g. the symbol "He") show up inside of normal words
    names = [answer, *map(normalize_answer, draft["aliases"])]
    names = [name for name in names if len(name) >= 4]
    for clue in draft["clues"]:
        if any(name in normalize_answer(clue) for name in names):
            raise ValueError(f"A clue gives away the answer: {clue}")

    return {"category": category, "clues": draft["clues"]}, {
        "answer": draft["answer"],
        "aliases": draft["aliases"],
        "fun_fact": draft["fun_fact"],
    }
