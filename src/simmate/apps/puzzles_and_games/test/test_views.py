import datetime

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from simmate.apps.puzzles_and_games.components import GAMES
from simmate.apps.puzzles_and_games.models import Puzzle, PuzzleAttempt
from simmate.website.htmx.components.base import LOCAL_COMPONENT_CACHE

URL = "/apps/puzzles_and_games/"


def get_component(puzzle):
    """
    Grabs the component that was made by the last page load of a puzzle.
    """
    return next(
        component
        for component in reversed(list(LOCAL_COMPONENT_CACHE.values()))
        if getattr(component, "puzzle", None) == puzzle
    )


@pytest.mark.django_db
def test_ai_puzzles_are_not_made_by_pages(client, user):
    response = client.get(f"{URL}daily-trivia/")
    assert "isn't ready yet" in response.content.decode()


@pytest.mark.django_db
def test_pages(client, user, ai_puzzles):
    today = timezone.now().date()
    assert client.get(URL).status_code == 200
    for name in GAMES:
        assert client.get(f"{URL}{name}/").status_code == 200
        assert client.get(f"{URL}{name}/{today}/").status_code == 200
        assert client.get(f"{URL}{name}/archive/").status_code == 200

    day = datetime.timedelta(days=1)
    too_old = today - day * (Puzzle.archive_days + 1)
    assert client.get(f"{URL}elementle/{today - day}/").status_code == 200
    for path in [today + day, too_old, "not-a-date"]:
        assert client.get(f"{URL}elementle/{path}/").status_code == 404
    assert client.get(f"{URL}chess/").status_code == 404


@pytest.mark.django_db
def test_solutions_are_hidden(client, user, ai_puzzles):
    today = timezone.now().date()
    for name in ["daily-trivia", "who-am-i"]:
        html = client.get(f"{URL}{name}/").content.decode()
        assert "HIDDEN-SECRET" not in html
    assert "CLUE-0" in html and "CLUE-1" not in html

    html = client.get(f"{URL}mini-crossword/").content.decode()
    words = Puzzle.objects.get(game="mini-crossword").solution["words"]
    assert not any(word in html for word in words)

    # the context only has the solution once the game is over
    for name in GAMES:
        client.get(f"{URL}{name}/")
        component = get_component(Puzzle.objects.get(game=name, date=today))
        assert "solution" not in component.get_context()


@pytest.mark.django_db
def test_playing_a_game(client, user):
    client.get(f"{URL}elementle/")
    puzzle = Puzzle.objects.get(game="elementle")
    url = f"/htmx/component/{get_component(puzzle).component_id}/submit_guess/"
    symbol = puzzle.solution["symbol"]
    wrong = "He" if symbol != "He" else "H"

    response = client.post(url, {"guess": "none"})
    assert "isn&#x27;t an element" in response.content.decode()
    client.post(url, {"guess": wrong})
    attempt = PuzzleAttempt.objects.get(user=user, puzzle=puzzle)
    assert len(attempt.state["guesses"]) == 1

    response = client.post(url, {"guess": symbol})
    assert "Leaderboard" in response.content.decode()
    attempt.refresh_from_db()
    assert attempt.is_won and attempt.is_on_time and attempt.score == 85

    # reopening the page shows the finished game
    html = client.get(f"{URL}elementle/").content.decode()
    assert "Leaderboard" in html


@pytest.mark.django_db
def test_streaks_and_leaderboard():
    today = timezone.now().date()
    users = [User.objects.create(username=name) for name in ["ann", "bob", "cat"]]

    def add_attempt(user, days_ago, score, minutes=1, is_on_time=True):
        puzzle = GAMES["elementle"].create_puzzle(
            today - datetime.timedelta(days=days_ago)
        )
        now = timezone.now()
        PuzzleAttempt.objects.create(
            puzzle=puzzle,
            user=user,
            score=score,
            is_won=score > 0,
            is_on_time=is_on_time,
            started_at=now - datetime.timedelta(minutes=minutes),
            finished_at=now,
        )
        return puzzle

    # today isn't done yet, day 3 was only played late, and days 4-6 are a run
    ann, bob, cat = users
    for days_ago in [1, 2, 4, 5, 6]:
        add_attempt(ann, days_ago, 100)
    add_attempt(ann, 3, 100, is_on_time=False)
    stats = PuzzleAttempt.get_user_stats(ann, "elementle")
    assert stats["streak"] == 2 and stats["best_streak"] == 3 and stats["played"] == 5
    assert PuzzleAttempt.get_user_stats(ann, "who-am-i")["played"] == 0

    add_attempt(ann, 0, 85, minutes=5)
    add_attempt(bob, 0, 85, minutes=2)
    puzzle = add_attempt(cat, 0, 100, is_on_time=False)
    leaders = [a.user.username for a in PuzzleAttempt.get_leaderboard(puzzle)]
    assert leaders == ["bob", "ann"]
