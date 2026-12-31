import json
from datetime import timedelta
from pathlib import Path

from django.utils import timezone

from simmate.compute import schedule
from simmate.config import settings
from simmate.utils import logger

from .components import GAMES
from .models import Puzzle


def make_upcoming_puzzles(
    game_name: str,
    ndays_ahead: int = 2,
    max_tries: int = 3,
    use_sample: bool = False,
):
    """
    Makes any missing puzzles for today and the next few days.

    Args:
        game_name: The name of the game.
        ndays_ahead: How many days of puzzles to keep ready, in case the llm is
            down for a while.
        max_tries: How many times to ask the llm for each puzzle, as its
            response can't always be used.
        use_sample: Whether to use the game's puzzle in `data/samples/` for every
            missing day instead of asking the llm. This is only for testing.
    """
    if not use_sample and not settings.chatbot.provider:
        logger.info(f"Skipping '{game_name}' puzzles because no chatbot is configured")
        return
    today = timezone.now().date()
    for days in range(ndays_ahead + 1):
        date = today + timedelta(days=days)
        if Puzzle.objects.filter(game=game_name, date=date).exists():
            continue
        if use_sample:
            file = Path(__file__).parent / "data" / "samples" / f"{game_name}.json"
            sample = json.loads(file.read_text())
            Puzzle.objects.create(game=game_name, date=date, **sample)
            continue
        for ntry in range(1, max_tries + 1):
            try:
                GAMES[game_name].create_puzzle(date)
                break
            except ValueError as error:
                logger.warning(f"Try {ntry} of {max_tries} failed: {error}")
                if ntry == max_tries:
                    raise


# There is one nightly task per game, so that a failure doesn't hold up the others
for game in GAMES.values():
    if game.uses_ai:
        schedule(
            interval="daily",
            at="01:00",
            name=f"make_upcoming_puzzles ({game.name})",
            game_name=game.name,
        )(make_upcoming_puzzles)
