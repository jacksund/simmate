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
Write the words and clues of a crossword for a daily science game played
by chemists and materials scientists. The topic is "{topic}".

- Give {nwords} single words that fit the topic, each {min_length} to {max_length}
  letters long. Do not use phrases, abbreviations, numbers, or hyphens.
- Most words should be {usual_length} letters long with common letters, so that they
  are easy to interlock. Include a few longer ones too.
- Do not give two forms of the same word (such as "ion" and "ions").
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

SIZES = {
    "mini": {
        "max_size": 9,
        "min_words": 12,
        "max_words": 16,
        # the rest are only for the llm's instructions and checking its words
        "nwords": 80,
        "min_length": 3,
        "max_length": 9,
        "usual_length": "3 to 6",
    },
    "midi": {
        "max_size": 13,
        "min_words": 16,
        "max_words": 24,
        "nwords": 100,
        "min_length": 5,
        "max_length": 11,
        "usual_length": "5 to 7",
    },
}
"""
The settings for each size of crossword. `max_size` is the most rows or columns
that a grid can have.
"""


def write_crossword(recent: list[str], size: str = "mini") -> tuple[dict, dict]:
    """
    Has the llm write words and clues, and then builds a grid from them.

    Args:
        recent: The words of recent puzzles, which should not be repeated.
        size: One of the `SIZES`.

    Returns:
        The content and solution of a crossword puzzle.

    Raises:
        ValueError: if the llm's response can't be used.
    """
    config = SIZES[size]
    draft = ask_llm(
        INSTRUCTIONS.format(
            topic=random.choice(TOPICS), recent=json.dumps(recent), **config
        ),
        SCHEMA,
    )
    clues = {}
    for entry in draft["entries"]:
        word = entry["word"].strip().upper()
        is_usable = (
            word.isascii()
            and word.isalpha()
            and config["min_length"] <= len(word) <= config["max_length"]
            and word not in entry["clue"].upper()
            and word not in recent
        )
        if is_usable:
            clues[word] = entry["clue"]
    return build_crossword(draft["title"], clues, size)


def build_crossword(
    title: str,
    clues: dict[str, str],
    size: str = "mini",
    ntries: int = 2000,
) -> tuple[dict, dict]:
    """
    Builds an interlocking grid from a list of words. Many random layouts are
    made, and the most tightly packed one is kept.

    Args:
        title: The title of the puzzle.
        clues: The clue for each (uppercase) word. Not all words will be used.
        size: One of the `SIZES`.
        ntries: How many layouts to try.

    Returns:
        The content and solution of a crossword puzzle.

    Raises:
        ValueError: if too few words fit together.
    """
    max_size, min_words, max_words = [
        SIZES[size][key] for key in ["max_size", "min_words", "max_words"]
    ]
    layouts = [
        _get_random_layout(list(clues), max_size, max_words) for _ in range(ntries)
    ]
    layouts = [layout for layout in layouts if len(layout) >= min_words]
    if not layouts:
        raise ValueError(f"Fewer than {min_words} words fit in the crossword")
    placements = max(layouts, key=_get_density)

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


def _get_density(placements: list[tuple]) -> float:
    """
    Scores how tightly words are packed, from 0 to 2. This is the fraction of
    letters that are in two words plus the fraction of the grid that is filled.
    """
    letters = _get_letters(placements)
    ncrossings = sum(len(word) for word, *_ in placements) - len(letters)
    rows, columns = zip(*letters)
    area = (max(rows) - min(rows) + 1) * (max(columns) - min(columns) + 1)
    return ncrossings / len(letters) + len(letters) / area


def _get_random_layout(
    words: list[str],
    max_size: int,
    max_words: int,
) -> list[tuple[str, int, int, bool]]:
    """
    Places words one at a time wherever they cross the most letters, starting
    from a random word and position.

    Returns:
        The word, row, column, and whether it goes across, for each placed word.
    """
    if not words:
        return []
    first = random.choice(words)
    row = random.randrange(max_size)
    column = random.randrange(max_size - len(first) + 1)
    new_placements = [(first, row, column, True)]
    placements = []
    letters = {}
    # cells already used by an across word can't be in another one (same for
    # down words)
    used = {True: set(), False: set()}
    unused_words = set(words)
    while new_placements:
        for placement in new_placements:
            placements.append(placement)
            cells = _get_letters([placement])
            letters.update(cells)
            used[placement[-1]].update(cells)
            # this also drops other forms of the word, like VOLT and VOLTS
            unused_words = {
                word
                for word in unused_words
                if not word.startswith(placement[0])
                and not placement[0].startswith(word)
            }

        options = []
        for word in unused_words:
            for (row, column), letter in letters.items():
                for i in range(len(word)):
                    if word[i] != letter:
                        continue
                    for is_across in [True, False]:
                        start = (row, column - i) if is_across else (row - i, column)
                        option = _get_new_placements(
                            (word, *start, is_across),
                            letters,
                            used,
                            unused_words,
                            max_size,
                        )
                        if not option or len(placements) + len(option) > max_words:
                            continue
                        nnew = len(_get_letters(option).keys() - letters.keys())
                        ncrossings = sum(len(word) for word, *_ in option) - nnew
                        # new cells have a small penalty, to keep the grid compact
                        score = ncrossings - 0.15 * nnew + 0.5 * random.random()
                        options.append((score, option))
        new_placements = max(options)[-1] if options else []
    return placements


def _get_new_placements(
    placement: tuple[str, int, int, bool],
    letters: dict[tuple[int, int], str],
    used: dict[bool, set[tuple[int, int]]],
    unused_words: set[str],
    max_size: int,
) -> list[tuple[str, int, int, bool]]:
    """
    Gives all words that are made by placing a new word. When it goes along the
    side of another word, the letters that now touch must also spell words.

    Returns:
        The new word and any others that it makes, or an empty list if the word
        can't be placed.
    """
    word, row, column, is_across = placement
    step = (0, 1) if is_across else (1, 0)
    end = (row + step[0] * (len(word) - 1), column + step[1] * (len(word) - 1))
    if min(row, column) < 0 or max(end) >= max_size:
        return []

    # the cells right before and after the word must be empty
    before = (row - step[0], column - step[1])
    after = (end[0] + step[0], end[1] + step[1])
    if before in letters or after in letters:
        return []

    placements = [placement]
    for (r, c), letter in _get_letters([placement]).items():
        if (r, c) in letters:
            if letters[r, c] != letter or (r, c) in used[is_across]:
                return []
            continue

        # read the letters on both sides of this one, in the other direction
        side_word = letter
        start = (r - step[1], c - step[0])
        while start in letters:
            if start in used[not is_across]:
                return []
            side_word = letters[start] + side_word
            start = (start[0] - step[1], start[1] - step[0])
        stop = (r + step[1], c + step[0])
        while stop in letters:
            if stop in used[not is_across]:
                return []
            side_word += letters[stop]
            stop = (stop[0] + step[1], stop[1] + step[0])
        if len(side_word) == 1:
            continue
        # forms of the same word can't be used together
        if side_word not in unused_words or any(
            side_word.startswith(other) or other.startswith(side_word)
            for other, *_ in placements
        ):
            return []
        placements.append(
            (side_word, start[0] + step[1], start[1] + step[0], not is_across)
        )
    return placements
