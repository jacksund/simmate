from functools import cached_property

from django.apps import apps
from django.db import transaction

from simmate.website.data_explorer.components import TableComponent
from simmate.website.htmx.components import UserInput

from ..models import Batch, InventoryRequest, InventoryRequestList, Mixture, Substance
from .chemical import ChemicalInput
from .sponsor import SponsorInput


class InventoryRequestComponent(
    TableComponent,
    UserInput,
    SponsorInput,
    ChemicalInput,
):
    table = InventoryRequest

    display_name = "Inventory Requests"
    description_short = (
        "Requests for new batches of substances or mixtures, such as "
        "compounds to make next (targets), more of something made before "
        "(remakes), and items to buy or have custom-made (orders)."
    )

    template_names = {
        "entries": "inventory_management/inventory_request/table.html",
        "entry": "inventory_management/inventory_request/view.html",
        "search": "inventory_management/inventory_request/form.html",
        "create": "inventory_management/inventory_request/form.html",
        "update": "inventory_management/inventory_request/form.html",
        "update_many": "inventory_management/inventory_request/form.html",
    }

    enabled_component_types = [
        "dashboard",
        "entries",
        "entry",
        "search",
        "create",
        "update",
        "update_many",
    ]

    @classmethod
    def has_permission(cls, user, component_type, table_entry=None) -> bool:
        # anyone can view & search, any signed-in user can make a request, and
        # admins, the submitter, the requester, or the assigned user can edit it.
        # Only admins can update many requests at once ("update_many"), as the
        # selected requests aren't checked one by one.
        if component_type in ["dashboard", "entries", "entry", "report", "search"]:
            return True
        if not user or not user.is_authenticated:
            return False
        if user.is_staff or component_type == "create":
            return True
        if component_type == "update":
            return user.id in [
                table_entry.submitted_by_id,
                table_entry.requested_by_id,
                table_entry.assigned_to_id,
            ]
        return False

    # -------------------------------------------------------------------------

    # ENTRY VIEW

    @classmethod
    def get_extra_entry_context(cls, request, table_entry: InventoryRequest) -> dict:
        # The projects that pay for this request, which are only linked when
        # the project management app is installed (None hides them)
        sponsorships = None
        if apps.is_installed("simmate.apps.project_management"):
            sponsorships = table_entry.sponsorships.select_related("project").order_by(
                "-percent", "id"
            )

        return {"sponsorships": sponsorships}

    # -------------------------------------------------------------------------

    @cached_property
    def request_list_id_options(self) -> list[tuple[int, str]]:
        # the current list of the form is kept even if it is older
        return InventoryRequestList.get_options(
            include_id=self.form_data.get("request_list_id")
        )

    # -------------------------------------------------------------------------

    # CREATE

    # The form has three sections, which are filled in one at a time:
    #   1. the requested item, which is searched for and selected (or described,
    #      if it is new) the same way as the chemical of the "Register
    #      Container" form (see `ChemicalInput`)
    #   2. the request info, where only the fulfillment type is required. This
    #      is saved (see `save_details`) before moving on.
    #   3. the sponsors, which are optional (see `SponsorInput`)

    required_inputs = ["fulfillment_type"]

    post_data_mappings = {
        **ChemicalInput.chemical_post_data_mappings,
        **SponsorInput.sponsor_post_data_mappings,
    }

    def mount_for_create(self):
        self.update_form("status", "Under Review")
        # most people request material for themselves, but this can be changed
        # to submit a request on behalf of someone else
        self.update_form("requested_by_id", self.request.user.id)
        self.update_form("search_query", "")
        self.clear_contents()

    def mount_extra(self):
        # The item can be given in the URL (e.g. by the "Request More" button
        # of a substance or mixture page), which is only parsed after
        # `mount_for_create`
        if self.component_type != "create":
            return
        substance_id = self.form_data.get("substance_id")
        mixture_id = self.form_data.get("mixture_id")
        try:
            if mixture_id:
                self.select_mixture(str(mixture_id))
            elif substance_id:
                self.select_substance(str(substance_id))
        except (Substance.DoesNotExist, Mixture.DoesNotExist):
            self.clear_contents()  # so the user searches for it instead

    is_details_saved: bool = False
    """
    Whether the user saved the request info (see `save_details`), which shows
    it as read-only and moves on to the sponsors.
    """

    def save_details(self):
        """
        Checks the request info and, if it is valid, shows it as read-only so
        that the user can move on to the sponsors.
        """
        # the rest is checked when the form is submitted
        if not self.form_data.get("fulfillment_type"):
            self.action_error = "Pick a fulfillment type (or 'Other')."
        else:
            self.is_details_saved = True

    def edit_details(self):
        """
        Goes back to editing the request info.
        """
        self.is_details_saved = False

    @property
    def section_states(self) -> dict[str, str]:
        """
        The state of each create form section ("item", "details", and
        "sponsors"), which sets its color in the form (as in the container
        form). Sections that are done are "done", the first one that is not is
        "active", and any after it are "waiting" (with their inputs hidden).
        The sponsors are optional, so the form can be submitted once the
        details are saved. Only the create form has states.
        """
        if self.component_type != "create":
            return {}
        if not self.is_chemical_done:
            return {"item": "active", "details": "waiting", "sponsors": "waiting"}
        if not self.is_details_saved:
            return {"item": "done", "details": "active", "sponsors": "waiting"}
        return {"item": "done", "details": "done", "sponsors": "active"}

    def check_form_for_create(self):
        self.check_chemical()
        self.check_required_inputs()
        self.check_request_list()
        self.check_sponsors()

    def check_request_list(self):
        request_list_id = self.form_data.get("request_list_id")
        if (
            request_list_id
            and not InventoryRequestList.objects.filter(id=request_list_id).exists()
        ):
            self.form_errors.append(
                "'request_list_id' must be the ID of an existing request list."
            )

    def unmount_for_create(self):
        super().unmount_for_create()
        self.table_entry.submitted_by = self.request.user

    def save_to_db_for_create(self):
        with transaction.atomic():
            # The item is registered first if it is new. The form only has its
            # typed IDs (e.g. "BCDF-123"), so the real ones are set here
            substance_id, mixture = self.save_chemical()
            self.table_entry.is_mixture = mixture is not None
            self.table_entry.substance_id = substance_id
            self.table_entry.mixture = mixture
            super().save_to_db_for_create()
            self.sponsor_requests([self.table_entry.id])

    # -------------------------------------------------------------------------

    # UPDATE

    # the requested substance or mixture can't be swapped once made
    mount_for_update_columns = [
        "status",
        "fulfillment_type",
        "amount",
        "amount_units",
        "needed_by",
        "requested_by_id",
        "assigned_to_id",
        "request_list_id",
        "supplier",
        "supplier_catalog_number",
        "estimated_cost",
        "batch_id",
        "comments",
    ]

    def check_form_for_update(self):
        self.check_required_inputs()

        # the fulfilling batch must be of the requested substance or mixture
        batch_id = self.form_data.get("batch_id")
        if (
            batch_id
            and not Batch.objects.filter(
                id=batch_id,
                substance_id=self.table_entry.substance_id,
                mixture_id=self.table_entry.mixture_id,
            ).exists()
        ):
            self.form_errors.append(
                "'batch_id' must be the ID of a batch of the requested substance "
                "or mixture."
            )
        self.check_request_list()

    # -------------------------------------------------------------------------

    # UPDATE MANY

    # e.g. approving or assigning every request of a list at once (from the
    # InventoryRequest table filtered by `request_list_id`)

    n_ids_to_update_max = InventoryRequestList.max_requests

    # the requested item and its fulfilling batch are set one request at a time
    ignore_on_update_many = [
        "is_mixture",
        "substance_id",
        "mixture_id",
        "batch_id",
    ]

    def check_form_for_update_many(self):
        super().check_form_for_update_many()
        self.check_request_list()
