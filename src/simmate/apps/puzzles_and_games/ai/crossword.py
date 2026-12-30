import json
import random

from simmate.apps.chatbot.utils import ask_llm

TOPICS = [
    "the periodic table",
    "laboratory equipment",
    "organic chemistry",
    "crystals and minerals",
    "metals and alloys",
    "batteries and energy",
    "polymers and plastics",
    "famous scientists",
    "spectroscopy and microscopy",
    "acids and bases",
    "kitchen chemistry",
    "quantum mechanics",
    "thermodynamics",
    "biochemistry",
    "space",
    "semiconductors",
]

INSTRUCTIONS = """
Write the words and clues of a small crossword for a daily science game played
by chemists and materials scientists. The topic is "{topic}".

- Give 25 single words that fit the topic, each 3 to 10 letters long. Do not use
  phrases, abbreviations, numbers, or hyphens.
- Favor short words (4 to 7 letters) with common letters, so that they are easy
  to interlock.
- Give each word a short, clever, and accurate clue (under 80 characters) that
  does not contain the word itself.
- Give the puzzle a short and fun title.
- Do not use any of these recent words: {recent}
"""

SCHEMA = {
    "title": "crossword_words",
    "description": "The title, words, and clues of a crossword.",
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "entries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "word": {"type": "string"},
                    "clue": {"type": "string"},
                },
                "required": ["word", "clue"],
            },
        },
    },
    "required": ["title", "entries"],
}

MAX_SIZE = 11
"""
The most rows or columns that a grid can have.
"""

MIN_WORDS = 8

MAX_WORDS = 12


def write_crossword(recent: list[str]) -> tuple[dict, dict]:
    """
    Has the llm write words and clues, and then builds a grid from them.

    Args:
        recent: The words of recent puzzles, which should not be repeated.

    Returns:
        The content and solution of a "Mini Crossword" puzzle.

    Raises:
        ValueError: if the llm's response can't be used.
    """
    draft = ask_llm(
        INSTRUCTIONS.format(topic=random.choice(TOPICS), recent=json.dumps(recent)),
        SCHEMA,
    )
    clues = {}
    for entry in draft["entries"]:
        word = entry["word"].strip().upper()
        is_usable = (
            word.isascii()
            and word.isalpha()
            and 3 <= len(word) <= 10
            and word not in entry["clue"].upper()
            and word not in recent
        )
        if is_usable:
            clues[word] = entry["clue"]
    return build_crossword(draft["title"], clues)


def build_crossword(
    title: str,
    clues: dict[str, str],
    ntries: int = 200,
) -> tuple[dict, dict]:
    """
    Builds an interlocking grid from a list of words. Many random layouts are
    made, and the one with the most words (and then most crossings) is kept.

    Args:
        title: The title of the puzzle.
        clues: The clue for each (uppercase) word. Not all words will be used.
        ntries: How many layouts to try.

    Returns:
        The content and solution of a "Mini Crossword" puzzle.

    Raises:
        ValueError: if too few words fit together.
    """
    layouts = [_get_random_layout(list(clues)) for _ in range(ntries)]
    # letters are shared at crossings, so fewer cells means more crossings
    placements = max(
        layouts,
        key=lambda layout: (
            len(layout),
            sum(len(word) for word, *_ in layout) - len(_get_letters(layout)),
        ),
    )
    if len(placements) < MIN_WORDS:
        raise ValueError(f"Only {len(placements)} words fit in the crossword")

    # shift the grid so that it starts from row 0 and column 0
    letters = _get_letters(placements)
    top = min(row for row, _ in letters)
    left = min(column for _, column in letters)
    placements = [(word, r - top, c - left, a) for word, r, c, a in placements]
    letters = _get_letters(placements)
    nrows = max(row for row, _ in letters) + 1
    ncolumns = max(column for _, column in letters) + 1

    # Words are numbered by their first cell, from left to right and then down.
    # An across and a down word can share a number.
    starts = sorted({(row, column) for _, row, column, _ in placements})
    numbers = {start: number for number, start in enumerate(starts, 1)}
    entries = []
    for word, row, column, is_across in placements:
        entries.append(
            {
                "number": numbers[row, column],
                "direction": "across" if is_across else "down",
                "row": row,
                "column": column,
                "length": len(word),
                "clue": clues[word],
            }
        )
    entries.sort(key=lambda entry: entry["number"])

    content = {
        "title": title,
        # None is a black square, and other cells have their number (or "")
        "grid": [
            [
                numbers.get((row, column), "") if (row, column) in letters else None
                for column in range(ncolumns)
            ]
            for row in range(nrows)
        ],
        "entries": entries,
    }
    solution = {
        "letters": {f"{r}-{c}": letter for (r, c), letter in letters.items()},
        # kept so that later puzzles don't repeat them
        "words": [word for word, *_ in placements],
    }
    return content, solution


def _get_letters(placements: list[tuple]) -> dict[tuple[int, int], str]:
    """
    Gives the letter in each (row, column) for a list of placed words.
    """
    letters = {}
    for word, row, column, is_across in placements:
        for i, letter in enumerate(word):
            cell = (row, column + i) if is_across else (row + i, column)
            letters[cell] = letter
    return letters


def _get_random_layout(words: list[str]) -> list[tuple[str, int, int, bool]]:
    """
    Places words one at a time (in a random order) wherever they cross the most
    words. Words that don't fit are skipped.

    Returns:
        The word, row, column, and whether it goes across, for each placed word.
    """
    if not words:
        return []
    words = random.sample(words, len(words))
    placements = [(words[0], 0, 0, True)]
    letters = _get_letters(placements)
    # cells already used by an across word can't be in another one (same for
    # down words)
    used = {True: set(letters), False: set()}
    for word in words[1:]:
        if len(placements) == MAX_WORDS:
            break
        options = []
        for (row, column), letter in letters.items():
            for i in range(len(word)):
                if word[i] != letter:
                    continue
                for is_across in [True, False]:
                    start = (row, column - i) if is_across else (row - i, column)
                    placement = (word, *start, is_across)
                    ncrossings = _count_crossings(placement, letters, used[is_across])
                    if ncrossings:
                        options.append((ncrossings, random.random(), placement))
        if options:
            placement = max(options)[-1]
            placements.append(placement)
            cells = _get_letters([placement])
            letters.update(cells)
            used[placement[-1]].update(cells)
    return placements


def _count_crossings(
    placement: tuple[str, int, int, bool],
    letters: dict[tuple[int, int], str],
    used: set[tuple[int, int]],
) -> int:
    """
    Counts how many words a new word would cross. Gives 0 if it can't be placed.
    """
    word, row, column, is_across = placement
    cells = _get_letters([placement])

    # the full grid must stay within the size limit
    for axis in [0, 1]:
        positions = [cell[axis] for cell in [*letters, *cells]]
        if max(positions) - min(positions) >= MAX_SIZE:
            return 0

    # the cells right before and after the word must be empty
    step = (0, 1) if is_across else (1, 0)
    before = (row - step[0], column - step[1])
    after = (row + step[0] * len(word), column + step[1] * len(word))
    if before in letters or after in letters:
        return 0

    ncrossings = 0
    for (r, c), letter in cells.items():
        if (r, c) in letters:
            if letters[r, c] != letter or (r, c) in used:
                return 0
            ncrossings += 1
        # new letters can't touch the side of another word
        elif (r + step[1], c + step[0]) in letters or (
            r - step[1],
            c - step[0],
        ) in letters:
            return 0
    return ncrossings
