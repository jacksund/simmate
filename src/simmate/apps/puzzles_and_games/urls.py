from django.urls import path

from . import views

urlpatterns = [
    path(route="", view=views.home, name="home"),
    path(route="<game_name>/", view=views.play, name="play"),
    path(route="<game_name>/archive/", view=views.archive, name="archive"),
    path(route="<game_name>/<date>/", view=views.play, name="play-date"),
]
