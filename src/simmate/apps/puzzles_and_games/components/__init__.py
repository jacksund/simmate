from .base import GameComponent
from .daily_trivia import DailyTriviaComponent
from .elementle import ElementleComponent
from .higher_or_lower import HigherOrLowerComponent
from .midi_crossword import MidiCrosswordComponent
from .mini_crossword import MiniCrosswordComponent
from .periodic_table_fill import PeriodicTableFillComponent
from .who_am_i import WhoamiComponent

GAMES: dict[str, type[GameComponent]] = {
    game.name: game
    for game in [
        MiniCrosswordComponent,
        MidiCrosswordComponent,
        DailyTriviaComponent,
        WhoamiComponent,
        PeriodicTableFillComponent,
        ElementleComponent,
        HigherOrLowerComponent,
    ]
}
"""
Every game by its name, in the order shown on the website.
"""
