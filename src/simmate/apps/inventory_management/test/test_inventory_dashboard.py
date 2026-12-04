from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from simmate.apps.inventory_management.components.dashboard import (
    InventoryDashboardComponent,
    format_compact,
)
from simmate.apps.inventory_management.models import (
    Batch,
    Container,
    InventoryRequest,
    InventoryRequestList,
    StorageLocation,
    Substance,
    UsageLog,
)


def test_format_compact():
    assert format_compact(1_280) == "1,280"
    assert format_compact(3_400_000_000) == "3.4B"
    assert format_compact(2_000_000_000_000) == "2T"


@pytest.mark.django_db
def test_dashboard(client):
    now = timezone.now()
    user = User.objects.create(username="chemist")
    building = StorageLocation.objects.create(
        name="Building 1", storage_type="building"
    )
    freezer = StorageLocation.objects.create(
        name="Freezer 1",
        storage_type="freezer",
        temperature_celsius=-20,
        parent_location=building,
    )
    substance = Substance.objects.create(id="BCD-012-3456", common_name="DMSO")

    expired = Batch.objects.create(
        is_mixture=False,
        substance=substance,
        is_depleted=False,
        expiration_date=now - timedelta(days=2),
    )
    expiring = Batch.objects.create(
        is_mixture=False,
        substance=substance,
        is_depleted=False,
        expiration_date=now + timedelta(days=10),
    )
    Batch.objects.create(is_mixture=False, substance=substance, is_depleted=False)

    low = Container.objects.create(
        batch=expired,
        location=freezer,
        initial_amount=100,
        current_amount=5,
        amount_units="g",
        is_depleted=False,
    )
    Container.objects.create(
        batch=expired,
        initial_amount=100,
        current_amount=0,
        amount_units="g",
        is_depleted=False,
    )
    Container.objects.create(
        batch=expiring,
        location=freezer,
        initial_amount=10,
        current_amount=10,
        amount_units="g",
        is_depleted=False,
    )
    UsageLog.objects.create(source_container=low, user=user, amount_removed=95)

    request_list = InventoryRequestList.objects.create(
        title="Round 3 targets", submitted_by=user
    )
    inventory_request = InventoryRequest.objects.create(
        is_mixture=False,
        substance=substance,
        status="Under Review",
        amount=50,
        amount_units="mg",
        requested_by=user,
        request_list=request_list,
    )

    batch_stats = InventoryDashboardComponent.get_batch_stats(now)
    assert batch_stats["nbatches"] == 3  # not inflated by the containers join
    assert batch_stats["nexpired"] == 1
    assert batch_stats["nexpiring"] == 1
    assert batch_stats["nunstored"] == 1

    container_stats = InventoryDashboardComponent.get_container_stats()
    assert container_stats["nlow"] == 1
    assert container_stats["nempty"] == 1
    assert container_stats["nunlocated"] == 1

    alerts = InventoryDashboardComponent.get_alerts(
        now, stats={**batch_stats, **container_stats}
    )
    assert len(alerts) == 6
    for alert in alerts:
        response = client.get(alert["url"])
        assert response.status_code == 200, alert["url"]

    top_level = InventoryDashboardComponent.get_sub_locations(parent_id=None)
    assert [location.name for location in top_level] == ["Building 1"]
    assert top_level[0].nsublocations == 1 and top_level[0].ncontainers == 0

    in_building = InventoryDashboardComponent.get_sub_locations(parent_id=building.id)
    assert in_building[0].ncontainers == 2 and in_building[0].is_cold

    expiring_batches = InventoryDashboardComponent.get_expiring_batches(now)
    assert [b.id for b in expiring_batches] == [expired.id, expiring.id]

    recent_requests = InventoryDashboardComponent.get_recent_requests()
    assert [r.id for r in recent_requests] == [inventory_request.id]
    assert recent_requests[0].was_made_before  # the substance has batches

    recent_lists = InventoryDashboardComponent.get_recent_request_lists()
    assert [rl.id for rl in recent_lists] == [request_list.id]
    assert recent_lists[0].num_requests == 1 and recent_lists[0].status == "Open"

    InventoryDashboardComponent._slow_context = None  # shared across tests
    response = client.get("/apps/inventory_management/")
    assert response.status_code == 200
    content = response.content.decode()
    assert "Needs Attention" in content
    assert "Storage Locations" in content
    assert "BCD-012-3456" in content
    assert "Freezer 1" in content
    assert "Building 1" in content
    assert inventory_request.display_id in content
    assert request_list.display_id in content
    assert "Round 3 targets" in content
    # only signed-in users can make requests
    assert "offcanvasNewRequest" not in content

    client.force_login(user)
    response = client.get("/apps/inventory_management/")
    assert response.status_code == 200
    content = response.content.decode()
    assert 'data-bs-target="#offcanvasNewRequest"' in content
    assert 'id="offcanvasNewRequest"' in content
    # the popout forms wait for their container or item to be found
    assert "Find the container first." in content
    assert "Select the requested item first." in content

    # the item can also be given in the URL, which shows the request info
    # (and its selectboxes open inside of the popout)
    response = client.get("/apps/inventory_management/", {"substance_id": substance.id})
    assert response.status_code == 200
    content = response.content.decode()
    assert 'name="fulfillment_type"' in content
    assert 'data-dropdown-parent="#offcanvasNewRequest"' in content
