# Puzzles and Games

--------------------------------------------------------------------------------

## About

The `puzzles_and_games` app adds science games to the website, with a new puzzle for each one every day. Everyone gets the same puzzle, and days start at midnight UTC.

| Game | Goal | Puzzles made by |
| --- | --- | --- |
| Mini Crossword | Solve a small crossword with a science theme | LLM |
| Midi Crossword | Solve a bigger crossword with longer words | LLM |
| Daily Trivia | Answer five multiple-choice questions | LLM |
| Who Am I? | Name the scientist, element, or compound from its clues | LLM |
| Periodic Table Fill | Fill in the missing elements | Element data |
| Elementle | Guess the element in 6 tries | Element data |
| Higher or Lower | Pick the element with the higher value, up to 10 in a row | Element data |

Signed-in users get streaks, stats, and a spot on the daily leaderboards. Puzzles from the last 60 days can be played from each game's archive, but these don't count toward streaks or leaderboards. If your server allows anonymous visitors, they can play too, but their results are not saved.

--------------------------------------------------------------------------------

## Installation

1. This app is installed by default. If you removed it, add it back with:
``` bash
simmate config add puzzles_and_games
```

2. Update your database to include custom tables from the app:
``` shell
simmate database update
```

3. Open the app at `/apps/puzzles_and_games/`. The games that use element data work right away.

--------------------------------------------------------------------------------

## Setting up the LLM games

1. Configure an LLM (see the [`chatbot` app](chatbot.md)).

2. Start the scheduler and at least one worker:
``` bash
simmate compute scheduler start
```

Each night at 01:00, the scheduler submits one task per game. Each task makes any missing puzzles for today and the next two days, so the games keep working if the LLM is down for a short time.

To make today's puzzles without waiting for the scheduler:
``` python
from simmate.database import connect
from simmate.apps.puzzles_and_games.schedules import make_upcoming_puzzles

for game in ["mini-crossword", "midi-crossword", "daily-trivia", "who-am-i"]:
    make_upcoming_puzzles(game)
```

--------------------------------------------------------------------------------

## Testing without an LLM

When working on the Mini or Midi Crossword, you can fill in any missing puzzles for today and the next two days with a saved sample. This makes no LLM calls and doesn't need an API key:

``` python
from simmate.database import connect
from simmate.apps.puzzles_and_games.schedules import make_upcoming_puzzles

for game in ["mini-crossword", "midi-crossword"]:
    make_upcoming_puzzles(game, use_sample=True)
```

Only use this for development, because every day gets the same puzzle. The other LLM games don't have a sample yet.

--------------------------------------------------------------------------------

## Replacing a bad puzzle

Trivia questions are answered a second time by the LLM without the answer key, and any that don't match are dropped. Mistakes can still get through. To replace a puzzle, delete it and make a new one:

``` python
import datetime

from simmate.database import connect
from simmate.apps.puzzles_and_games.components import GAMES
from simmate.apps.puzzles_and_games.models import Puzzle

date = datetime.date(2027, 1, 15)
Puzzle.objects.get(game="daily-trivia", date=date).delete()
GAMES["daily-trivia"].create_puzzle(date)
```

!!! warning
    Deleting a puzzle also deletes everyone's results for it.

!!! warning
    Do not add the `Puzzle` table to the `website.data` setting, because the data explorer would show the solutions.
