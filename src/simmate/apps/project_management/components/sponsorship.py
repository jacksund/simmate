from functools import cached_property

from django.core.exceptions import ValidationError

from simmate.apps.inventory_management.models import (
    InventoryRequest,
    InventoryRequestList,
)
from simmate.website.data_explorer.components import TableComponent

from ..models import Sponsorship
from .mixins import ProjectInput


class SponsorshipComponent(TableComponent, ProjectInput):
    table = Sponsorship

    display_name = "Sponsorships"
    description_short = (
        "Projects paying toward inventory requests (e.g. targets to make or "
        "items to buy), where each covers a percent of the cost."
    )

    enabled_component_types = [
        "dashboard",
        "entries",
        "entry",
        "create",
        "update",
    ]

    template_names = {
        "entries": "project_management/sponsorship/table.html",
        "entry": "project_management/sponsorship/view.html",
        "create": "project_management/sponsorship/form.html",
        "update": "project_management/sponsorship/form.html",
    }

    @classmethod
    def has_permission(cls, user, component_type, table_entry=None) -> bool:
        # anyone can view, any signed-in user can add a sponsorship, and admins,
        # the user that added it, or the project's leaders can edit it
        if component_type in ["dashboard", "entries", "entry"]:
            return True
        if not user or not user.is_authenticated:
            return False
        if user.is_staff or component_type == "create":
            return True
        if component_type == "update":
            # leaders are prefetched by `get_web_queryset`, so this doesn't
            # query for each row of a table
            return user.id == table_entry.added_by_id or user.id in [
                leader.id for leader in table_entry.project.leaders.all()
            ]
        return False

    # -------------------------------------------------------------------------

    @cached_property
    def request_list_id_options(self) -> list[tuple[int, str]]:
        return InventoryRequestList.get_options()

    # -------------------------------------------------------------------------

    # CREATE

    # A sponsorship is made for either a single request (typed by its ID, e.g.
    # "REQ-123") or every request of a request list. The requests are looked
    # up when the form is checked and saved to `inventory_request_ids`.

    required_inputs = [
        "project_id",
        "percent",
    ]

    inventory_request_ids: list[int] = None

    def mount_for_create(self):
        self.update_form("percent", 100)

    def check_form_for_create(self):
        self.check_required_inputs()

        request_id = str(self.form_data.get("inventory_request_id") or "").strip()
        request_list_id = self.form_data.get("request_list_id")
        if bool(request_id) == bool(request_list_id):
            self.form_errors.append(
                "Give either an inventory request ID or a request list (not both)."
            )
            return

        if request_id:
            try:
                inventory_request = InventoryRequest.get_by_display_id(request_id)
            except InventoryRequest.DoesNotExist:
                self.form_errors.append(
                    "'inventory_request_id' must be the ID of an existing request "
                    "(e.g. REQ-123)."
                )
                return
            self.inventory_request_ids = [inventory_request.id]
        else:
            self.inventory_request_ids = list(
                InventoryRequest.objects.filter(
                    request_list_id=request_list_id
                ).values_list("id", flat=True)
            )
            if not self.inventory_request_ids:
                self.form_errors.append("The request list has no requests.")

    def unmount_for_create(self):
        return  # the sponsorships are made by `sponsor_requests` in one step

    def save_to_db_for_create(self):
        if self._db_save_completed:
            # might be a duplicate call (e.g. a double click) so we exit
            raise Exception(
                "This sponsorship was already saved. You might have a race condition."
            )
        sponsorships = Sponsorship.sponsor_requests(
            project_id=self.form_data["project_id"],
            inventory_request_ids=self.inventory_request_ids,
            percent=self.form_data["percent"],
            max_cost=self.form_data.get("max_cost"),
            added_by=self.request.user,
            comments=self.form_data.get("comments"),
        )
        # for a request list, this opens the first of its sponsorships
        self.table_entry = sponsorships[0]
        self._db_save_completed = True

    def submit_form(self):
        try:
            return super().submit_form()
        except ValidationError as error:
            # e.g. a request would be sponsored for more than 100%. Nothing was
            # saved, so the form is shown again with the errors.
            self.form_errors = error.messages
            return None

    # -------------------------------------------------------------------------

    # UPDATE

    # the project and request can't be swapped once made
    mount_for_update_columns = [
        "percent",
        "max_cost",
        "comments",
    ]

    def check_form_for_update(self):
        # `required_inputs` also has the project, which is not on this form
        if self.form_data.get("percent") in [None, ""]:
            self.form_errors.append("'percent' is a required input.")
            return

        self.form_errors += Sponsorship.check_sponsorships(
            project_id=self.table_entry.project_id,
            inventory_request_ids=[self.table_entry.inventory_request_id],
            percent=self.form_data["percent"],
            max_cost=self.form_data.get("max_cost"),
            exclude_id=self.table_entry.id,
        )
