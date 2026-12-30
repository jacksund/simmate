import datetime

from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from .components import GAMES, GameComponent
from .models import Puzzle, PuzzleAttempt


def _get_game(game_name: str) -> type[GameComponent]:
    if game_name not in GAMES:
        raise Http404(f"Unknown game: '{game_name}'")
    return GAMES[game_name]


def home(request):
    today = timezone.now().date()
    attempts, stats, game_stats = {}, None, {}
    if request.user.is_authenticated:
        attempts = {
            attempt["puzzle__game"]: attempt
            for attempt in PuzzleAttempt.objects.filter(
                user=request.user, puzzle__date=today
            ).values("puzzle__game", "score", "finished_at")
        }
        stats, game_stats = PuzzleAttempt.get_all_user_stats(request.user)

    games = [
        {
            "game": game,
            "attempt": attempts.get(game.name),
            "is_ready": bool(game.get_ready_dates([today])),
            "stats": game_stats.get(game.name),
        }
        for game in GAMES.values()
    ]
    context = {
        "page_title": "Puzzles and Games",
        "breadcrumbs": ["Apps", "Puzzles and Games"],
        "today": today,
        "games": games,
        "stats": stats,
    }
    return render(request, "puzzles_and_games/home.html", context)


def play(request, game_name: str, date: str = None):
    game = _get_game(game_name)
    today = timezone.now().date()
    breadcrumbs = ["Apps", "Puzzles and Games", game.title]
    if date:
        try:
            puzzle_date = datetime.date.fromisoformat(date)
        except ValueError:
            raise Http404(f"Invalid date: '{date}'")
        breadcrumbs.append(date)
    else:
        puzzle_date = today
    days_ago = (today - puzzle_date).days
    if not 0 <= days_ago <= Puzzle.archive_days:
        raise Http404("This puzzle is not available")

    context = {
        "page_title": game.title,
        "breadcrumbs": breadcrumbs,
        "game": game,
        "date": puzzle_date,
        "puzzle": game.get_puzzle(puzzle_date),
    }
    return render(request, "puzzles_and_games/play.html", context)


def archive(request, game_name: str):
    game = _get_game(game_name)
    today = timezone.now().date()
    dates = [
        today - datetime.timedelta(days=days) for days in range(Puzzle.archive_days + 1)
    ]
    dates = sorted(game.get_ready_dates(dates), reverse=True)

    attempts = {}
    if request.user.is_authenticated:
        attempts = {
            attempt["puzzle__date"]: attempt
            for attempt in PuzzleAttempt.objects.filter(
                user=request.user, puzzle__game=game.name, puzzle__date__in=dates
            ).values("puzzle__date", "score", "finished_at")
        }
    context = {
        "page_title": f"{game.title} Archive",
        "breadcrumbs": ["Apps", "Puzzles and Games", game.title, "Archive"],
        "game": game,
        "puzzles": [
            {"date": date.isoformat(), "attempt": attempts.get(date)} for date in dates
        ],
    }
    return render(request, "puzzles_and_games/archive.html", context)
