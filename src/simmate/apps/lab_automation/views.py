from django.contrib.auth.decorators import login_required
from django.core.mail import EmailMessage
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.dateparse import parse_datetime

from simmate.config import settings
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
        "stir_on_time": 5,  (or null to stir continuously)
        "stir_off_time": 55,
        "stir_alternate": true,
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
    hot_plate.stir_on_time = data.get("stir_on_time")
    hot_plate.stir_off_time = data.get("stir_off_time", 0)
    hot_plate.stir_alternate = data.get("stir_alternate", False)
    hot_plate.remote_control = data.get("remote_control", True)
    hot_plate.status = "Running"
    hot_plate.error = None
    hot_plate.error_message = None
    hot_plate.warning = None
    hot_plate.warning_message = None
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

    When the hot plate finds a hardware failure, it turns its heater off and
    sends an "error" with its next sync. This clears the target temperature and
    emails the owner. The heater then stays off until a new target is set.

    Every sync also has the device's current "warning" (or null). These are
    problems that only need someone's attention, so the owner is emailed when a
    new one starts, but nothing else changes.

    Expects JSON data:
    {
        "status": "Running",  (or "Stopped" / "Failed" on its final sync)
        "readings": [
            {
                "timestamp": "2026-12-07T15:30:00+00:00",
                "temperature": 58.2,
                "target_temperature": 60.0,
                "stir_speed": 0.5,
                "stir_on_time": 5,
                "stir_off_time": 55,
                "stir_alternate": true,
                "heater_duty": 0.35
            },
            ...
        ],
        "error": {  (only when it changed since the last sync, or null if cleared)
            "name": "SuddenTemperatureDrop",
            "message": "The temperature fell from 60.1 to 41.5 °C in ..."
        },
        "warning": {  (or null)
            "name": "TemperatureOffTarget",
            "message": "The temperature is 5.1 °C below the target ..."
        }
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
                stir_on_time=reading.get("stir_on_time"),
                stir_off_time=reading.get("stir_off_time"),
                stir_alternate=reading.get("stir_alternate"),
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
        latest = readings[-1]
        hot_plate.target_temperature = latest.get("target_temperature")
        hot_plate.target_stir_speed = latest.get("stir_speed") or 0
        hot_plate.stir_on_time = latest.get("stir_on_time")
        hot_plate.stir_off_time = latest.get("stir_off_time") or 0
        hot_plate.stir_alternate = latest.get("stir_alternate") or False
        update_fields += [
            "target_temperature",
            "target_stir_speed",
            "stir_on_time",
            "stir_off_time",
            "stir_alternate",
        ]

    is_new_error = False
    if "error" in request.data:
        error = request.data["error"]
        if error:
            # a device sends its error again if it never got our response
            is_new_error = error["name"] != hot_plate.error
            hot_plate.error = error["name"]
            hot_plate.error_message = error["message"]
            # otherwise, we'd tell the device to turn its heater back on
            hot_plate.target_temperature = None
            update_fields += ["target_temperature"]
        else:
            hot_plate.error = None
            hot_plate.error_message = None
        update_fields += ["error", "error_message"]

    is_new_warning = False
    if "warning" in request.data:
        warning = request.data["warning"]
        if warning:
            is_new_warning = warning["name"] != hot_plate.warning
            hot_plate.warning = warning["name"]
            hot_plate.warning_message = warning["message"]
        else:
            hot_plate.warning = None
            hot_plate.warning_message = None
        update_fields += ["warning", "warning_message"]

    hot_plate.save(update_fields=update_fields)

    # email the owner when a new problem starts
    url = request.build_absolute_uri(hot_plate.get_absolute_url())
    subject = None
    if is_new_error:
        subject = f"{hot_plate.name} needs attention ({hot_plate.error})"
        body = (
            f"{hot_plate.error_message}\n\n"
            f"{hot_plate.name} no longer has a target temperature. Once this is "
            "fixed, turn its heater back on from its controls (or restart it, if "
            f"remote control is off): {url}"
        )
    elif is_new_warning:
        subject = f"{hot_plate.name} needs attention ({hot_plate.warning})"
        body = (
            f"{hot_plate.warning_message}\n\n"
            f"{hot_plate.name} is still running as usual. This warning clears by "
            f"itself once the problem is fixed: {url}"
        )
    if subject and hot_plate.owner and hot_plate.owner.email:
        email = EmailMessage(
            subject=f"{settings.website.email.subject_prefix}{subject}",
            body=body,
            to=[hot_plate.owner.email],
        )
        email.send(fail_silently=True)

    return JsonResponse(
        {
            "target_temperature": hot_plate.target_temperature,
            "target_stir_speed": hot_plate.target_stir_speed,
            "stir_on_time": hot_plate.stir_on_time,
            "stir_off_time": hot_plate.stir_off_time,
            "stir_alternate": hot_plate.stir_alternate,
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
