import pytest
from django.utils import timezone

from simmate.apps.lab_automation.components import (
    AirQualityComponent,
    AmbientTempComponent,
    HumidityComponent,
    LabDashboardComponent,
)
from simmate.apps.lab_automation.components.dashboard import TASKS
from simmate.apps.lab_automation.models import (
    StirringHotPlate,
    StirringHotPlateReading,
)

SENSORS = [
    AmbientTempComponent,
    HumidityComponent,
    AirQualityComponent,
]


def test_alerts():
    messages = " ".join(a["message"] for a in LabDashboardComponent.get_alerts())
    for task in TASKS["failed"]:
        assert task["name"] in messages


@pytest.mark.parametrize("sensor", SENSORS)
def test_sensor(sensor):
    for _ in range(3):
        x, y = sensor.get_latest_data()
    assert len(x) == len(y) >= 3
    if sensor.value_range:
        assert all(sensor.value_range[0] <= v <= sensor.value_range[1] for v in y)

    status, theme = sensor().get_status(sensor.target)
    assert (status, theme) == ("nominal", "success")


def test_sensor_histories_are_separate():
    assert AmbientTempComponent.history_y is not HumidityComponent.history_y


@pytest.mark.django_db
def test_dashboard_page(client):
    hot_plate = StirringHotPlate.objects.create(
        name="Test Hotplate",
        status="Running",
        target_temperature=60,
        target_stir_speed=0.5,
    )
    for temperature in [25, 30]:
        StirringHotPlateReading.objects.create(
            hot_plate=hot_plate,
            timestamp=timezone.now(),
            temperature=temperature,
            target_temperature=60,
            stir_speed=0.5,
            heater_duty=1,
        )

    response = client.get("/apps/lab_automation/")
    assert response.status_code == 200
    content = response.content.decode()
    assert "Lab Automation" in content
    assert "Task Board" in content
    assert "People and robots working in the lab" in content
    assert "Test Hotplate" in content
    assert "Ambient Temp" in content
