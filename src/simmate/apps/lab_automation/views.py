from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.dateparse import parse_datetime

from simmate.website.utils import api_view

from .models import StirringHotPlate, StirringHotPlateReading


def home(request):
    """
    Lab Automation dashboard. All panels are rendered by the
    `LabDashboardComponent`, and each sensor card refreshes itself.
    """
    context = {
        "page_title": "Lab Automation",
        "breadcrumbs": ["Apps", "Lab Automation"],
    }
    return render(request, "lab_automation/home.html", context)


# -----------------------------------------------------------------------------
# REST endpoints used by devices (e.g. `simmate-lab hotplate start`)
# -----------------------------------------------------------------------------

# NOTE: only staff can run & stop devices for now.


@api_view(["POST"])
@login_required
def start_stirring_hot_plate(request):
    """
    Registers a stirring hot plate as running, creating it if this is the
    first time its name is used. The hardware settings and starting targets
    are saved on the device.

    Expects JSON data:
    {
        "name": "Hotplate 1",
        "stirrer_pins": [23, 24],
        "heater_pin": 16,
        "temp_sensor_id": "28-0123456789ab",
        "computer_system": "raspberrypi",
        "target_temperature": 60.0,  (or null for heater off)
        "target_stir_speed": 0.5,
        "remote_control": true
    }
    """
    if not request.user.is_staff and not request.user.is_superuser:
        return JsonResponse(
            {"detail": "Only staff users can run lab devices."}, status=403
        )

    data = request.data
    hot_plate, _ = StirringHotPlate.objects.get_or_create(name=data["name"])

    # don't let two computers run the same device at once
    if hot_plate.is_online and hot_plate.computer_system != data["computer_system"]:
        return JsonResponse(
            {
                "detail": (
                    f"'{hot_plate.name}' is already running on "
                    f"{hot_plate.computer_system}. Stop it first or pick "
                    "another name."
                )
            },
            status=409,
        )

    hot_plate.stirrer_forward_pin, hot_plate.stirrer_backward_pin = data["stirrer_pins"]
    hot_plate.heater_pin = data["heater_pin"]
    hot_plate.temp_sensor_id = data.get("temp_sensor_id")
    hot_plate.computer_system = data["computer_system"]
    hot_plate.target_temperature = data.get("target_temperature")
    hot_plate.target_stir_speed = data.get("target_stir_speed", 0)
    hot_plate.remote_control = data.get("remote_control", True)
    hot_plate.status = "Running"
    hot_plate.shutdown_flag = False
    hot_plate.owner = request.user
    hot_plate.save()

    return JsonResponse({"id": hot_plate.id})


@api_view(["POST"])
@login_required
def sync_stirring_hot_plate(request, hot_plate_id: int):
    """
    Saves a running hot plate's new readings and status, and sends back its
    current targets. Devices call this every few seconds, so it also serves
    as their heartbeat.

    When the hot plate's `remote_control` is off, the device ignores the
    targets sent back. Instead, its saved targets are overwritten with the
    ones the device is actually using (from its latest reading).

    Expects JSON data:
    {
        "status": "Running",  (or "Stopped" / "Failed" on its final sync)
        "readings": [
            {
                "timestamp": "2026-12-07T15:30:00+00:00",
                "temperature": 58.2,
                "target_temperature": 60.0,
                "stir_speed": 0.5,
                "heater_duty": 0.35
            },
            ...
        ]
    }
    """
    if not request.user.is_staff and not request.user.is_superuser:
        return JsonResponse(
            {"detail": "Only staff users can run lab devices."}, status=403
        )

    hot_plate = StirringHotPlate.objects.filter(id=hot_plate_id).first()
    if not hot_plate:
        return JsonResponse({"detail": "Hot plate not found."}, status=404)

    status = request.data.get("status", "Running")
    if status not in StirringHotPlate.status_options:
        return JsonResponse({"detail": f"Invalid status: {status}"}, status=400)

    readings = request.data.get("readings", [])
    StirringHotPlateReading.objects.bulk_create(
        [
            StirringHotPlateReading(
                hot_plate=hot_plate,
                timestamp=parse_datetime(reading["timestamp"]),
                temperature=reading.get("temperature"),
                target_temperature=reading.get("target_temperature"),
                stir_speed=reading.get("stir_speed"),
                heater_duty=reading.get("heater_duty"),
            )
            for reading in readings
        ]
    )

    # Saving also bumps `updated_at`, which is the device's heartbeat.
    hot_plate.status = status
    update_fields = ["status", "updated_at"]

    # Targets are only saved for devices without remote control, which are
    # the source of truth for their own targets. Otherwise, we leave them
    # alone so that we never overwrite changes made since the last sync.
    if not hot_plate.remote_control and readings:
        hot_plate.target_temperature = readings[-1].get("target_temperature")
        hot_plate.target_stir_speed = readings[-1].get("stir_speed") or 0
        update_fields += ["target_temperature", "target_stir_speed"]

    hot_plate.save(update_fields=update_fields)

    return JsonResponse(
        {
            "target_temperature": hot_plate.target_temperature,
            "target_stir_speed": hot_plate.target_stir_speed,
            "shutdown_flag": hot_plate.shutdown_flag,
        }
    )


@api_view(["POST"])
@login_required
def stop_stirring_hot_plate(request):
    """
    Asks a running hot plate to stop. The device turns off its heater and
    stirrer at its next sync.

    Expects JSON data: {"name": "Hotplate 1"}
    """
    if not request.user.is_staff and not request.user.is_superuser:
        return JsonResponse(
            {"detail": "Only staff users can run lab devices."}, status=403
        )

    nupdated = StirringHotPlate.objects.filter(name=request.data.get("name")).update(
        shutdown_flag=True
    )
    if not nupdated:
        return JsonResponse({"detail": "Hot plate not found."}, status=404)

    return JsonResponse({"detail": "Stop requested."})
