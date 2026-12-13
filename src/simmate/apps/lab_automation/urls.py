from django.urls import path

from . import views

urlpatterns = [
    path(route="", view=views.home, name="home"),
    # REST endpoints used by devices (e.g. `simmate-lab hotplate start`)
    path(
        route="stirring_hot_plates/start/",
        view=views.start_stirring_hot_plate,
        name="api_start_stirring_hot_plate",
    ),
    path(
        route="stirring_hot_plates/<int:hot_plate_id>/sync/",
        view=views.sync_stirring_hot_plate,
        name="api_sync_stirring_hot_plate",
    ),
    path(
        route="stirring_hot_plates/stop/",
        view=views.stop_stirring_hot_plate,
        name="api_stop_stirring_hot_plate",
    ),
]
