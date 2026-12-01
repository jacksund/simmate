from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import cached_property

from django.db import transaction
from django.utils import timezone

from simmate.website.data_explorer.components import TableComponent

from ..models import (
    Batch,
    Container,
    StorageLocation,
    Substance,
    UsageLog,
)
from .batch import BatchComponent
from .chemical import ChemicalInput
from .dashboard import InventoryDashboardComponent


class ContainerComponent(TableComponent, ChemicalInput):
    table = Container

    template_names = {
        "entries": "inventory_management/container/table.html",
        "entry": "inventory_management/container/view.html",
        "search": "inventory_management/container/form.html",
        "create": "inventory_management/container/form.html",
        "update": "inventory_management/container/form.html",
    }

    display_name = "Containers"
    description_short = (
        "Containers are specific vessels that contain part (or all) of a batch. A "
        "single batch can have multiple containers because batches might need to be "
        "split up and/or have different storage destinations."
    )

    enabled_component_types = [
        "dashboard",
        "entries",
        "entry",
        "create",
        "update",
    ]

    # -------------------------------------------------------------------------

    # CREATE

    # Registering a container has four sections, which are filled in order:
    #   1. Chemical: the user searches for what is in the container and
    #      selects an existing substance or mixture, or describes a new one
    #      (see `ChemicalInput`).
    #   2. Batch: existing contents can be added to one of their batches.
    #      Otherwise, a new batch is made (and saved before moving on), along
    #      with a log of the reagents used to make it.
    #   3. Location: where the container is stored, picked by browsing the
    #      storage locations like folders (or by adding a new one).
    #   4. Container Info: how much is in the container, its barcode, etc.
    # Batch inputs are prefixed with "batch__" so that they are not mistaken
    # for container columns.

    required_inputs = [
        "location_id",
        # "barcode",
        "initial_amount",
        "amount_units",
    ]

    batch__batch_type_options = Batch.batch_type_options

    post_data_mappings = {
        **ChemicalInput.chemical_post_data_mappings,
        "new_location__name": str,
        # each reagent row gives one entry to these lists. They stay as str so
        # that blank rows can be parsed
        "reagent_containers": list[str],
        "reagent_amounts": list[str],
    }

    def mount_for_create(self):
        self.update_form("amount_units", "mg")
        self.update_form("is_depleted", False)
        self.update_form("search_query", "")
        self.update_form("reagent_containers", [])
        self.update_form("reagent_amounts", [])
        self.clear_contents()

    # -------------------------------------------------------------------------

    # Contents (see `ChemicalInput`), which also sets or resets the batch

    def select_substance(self, substance_id: str):
        super().select_substance(substance_id)
        # the user picks from the batches table, unless there are none
        self.form_data["batch_mode"] = None if self.existing_batches else "new"

    def select_mixture(self, mixture_id: str):
        super().select_mixture(mixture_id)
        # the user picks from the batches table, unless there are none
        self.form_data["batch_mode"] = None if self.existing_batches else "new"

    def select_new_substance(self):
        super().select_new_substance()
        self.form_data["batch_mode"] = "new"

    def clear_contents(self):
        super().clear_contents()
        self.form_data.pop("batch_id", None)
        self.form_data["batch_mode"] = None
        self.is_new_batch_saved = False

    def fill_from_description(self, parsed: dict):
        # new mixtures can't have existing batches
        if self.form_data["contents_mode"] == "new_mixture":
            self.form_data["batch_mode"] = "new"
        for key, value in (parsed.get("batch") or {}).items():
            if value not in (None, ""):
                self.form_data[f"batch__{key}"] = value
        for key, value in (parsed.get("container") or {}).items():
            if value not in (None, ""):
                self.form_data[key] = value

    # -------------------------------------------------------------------------

    # Batch (existing or new) and the reagents used to make new batches

    is_new_batch_saved: bool = False
    """
    Whether the user saved the new batch's details (see `save_new_batch`),
    which shows them as read-only and marks the batch section as done.
    """

    @property
    def existing_batches(self) -> list[Batch]:
        """
        The most recent batches of the selected substance or mixture.
        """
        entry = self.selected_entry
        if entry is None:
            return []
        column = "substance" if isinstance(entry, Substance) else "mixture"
        return list(Batch.objects.filter(**{column: entry}).order_by("-id")[:10])

    def select_batch(self, batch_id: int = None):
        """
        Adds the container to an existing batch, or to a new batch when no
        `batch_id` is given.
        """
        self.is_new_batch_saved = False
        if batch_id is None:
            self.form_data["batch_mode"] = "new"
            self.form_data.pop("batch_id", None)
            return
        batch = Batch.objects.get(id=batch_id)
        self.form_data["batch_mode"] = "existing"
        self.form_data["batch_id"] = batch.id
        # containers of a batch share its units (see `check_form_for_create`)
        if batch.amount_units:
            self.form_data["amount_units"] = batch.amount_units

    def clear_batch(self):
        """
        Goes back to picking from the batches of the selected chemical.
        """
        self.form_data["batch_mode"] = None
        self.form_data.pop("batch_id", None)
        self.is_new_batch_saved = False

    def save_new_batch(self):
        """
        Checks the new batch's details and, if they are valid, shows them as
        read-only so that the user can move on to the next section.
        """
        errors = []
        if not self.form_data.get("batch__batch_type"):
            errors.append("Pick a batch type (or 'Unknown').")

        # blank reagent rows are dropped so that only real ones are listed
        rows = [
            (container, amount)
            for container, amount in self.reagent_rows
            if container or amount
        ]
        self.form_data["reagent_containers"] = [container for container, _ in rows]
        self.form_data["reagent_amounts"] = [amount for _, amount in rows]
        for container, amount in rows:
            try:
                Container.get_by_barcode_or_id(container)
            except Container.DoesNotExist as error:
                errors.append(str(error))
            try:
                if Decimal(amount) <= 0:
                    raise InvalidOperation()
            except (InvalidOperation, TypeError):
                errors.append(
                    "The amount used from each parent batch's container must be "
                    f"greater than 0 (got '{amount}')."
                )

        if errors:
            self.action_error = " ".join(errors)
        else:
            self.is_new_batch_saved = True

    def edit_new_batch(self):
        """
        Goes back to editing the new batch's details.
        """
        self.is_new_batch_saved = False

    @property
    def reagent_rows(self) -> list[tuple]:
        """
        The (container, amount) of each reagent row in the form.
        """
        return list(
            zip(
                self.form_data["reagent_containers"],
                self.form_data["reagent_amounts"],
            )
        )

    def add_reagent(self):
        self.form_data["reagent_containers"].append("")
        self.form_data["reagent_amounts"].append("")

    def remove_reagent(self, index: int):
        self.form_data["reagent_containers"].pop(index)
        self.form_data["reagent_amounts"].pop(index)

    # -------------------------------------------------------------------------

    # Location (browsing the storage locations like folders, and selecting or
    # adding one). The selected location is the container's `location_id`.

    browse_location_id: int = None
    """
    The location open in the location picker, or None for the top-level
    locations.
    """

    browse_page: int = 1
    """
    The page of the open location's sub-locations being shown.
    """

    is_creating_location: bool = False
    """
    Whether the form for adding a new location inside of the open location
    is shown (see `toggle_new_location`).
    """

    new_location__storage_type_options = StorageLocation.storage_type_options

    @property
    def browse_path(self) -> list[StorageLocation]:
        """
        The locations from the top level down to the open location (i.e. the
        picker's breadcrumb). Empty when viewing the top-level locations.
        """
        if self.browse_location_id is None:
            return []
        return StorageLocation.objects.get(id=self.browse_location_id).get_path()

    @property
    def browse_sub_locations(self):
        """
        The page of sub-locations shown in the picker (the same as the
        dashboard's location browser).
        """
        return InventoryDashboardComponent.get_sub_locations(
            self.browse_location_id, self.browse_page
        )

    @property
    def selected_location_path(self) -> list[StorageLocation]:
        """
        The locations from the top level down to the selected location.
        """
        return StorageLocation.objects.get(id=self.form_data["location_id"]).get_path()

    def open_location(self, location_id: int = None, page: int = 1):
        """
        Opens a location in the location picker, or the top-level locations
        when no `location_id` is given.
        """
        self.browse_location_id = location_id
        self.browse_page = page
        self.is_creating_location = False

    def toggle_new_location(self):
        """
        Shows or hides the form for adding a new location inside of the open
        location.
        """
        self.is_creating_location = not self.is_creating_location

    def select_location(self, location_id: int):
        self.form_data["location_id"] = StorageLocation.objects.get(id=location_id).id

    def clear_location(self):
        """
        Goes back to the location picker, which is still on the same folder.
        """
        self.form_data.pop("location_id", None)

    def create_location(self):
        """
        Adds a new location inside of the open location (or at the top level),
        and selects it.
        """
        name = str(self.form_data.get("new_location__name") or "").strip()
        if not name:
            self.action_error = "Give the new location a name."
            return
        temperature = self.form_data.get("new_location__temperature_celsius")
        location = StorageLocation.objects.create(
            name=name,
            storage_type=self.form_data.get("new_location__storage_type") or None,
            # blank means the temperature is unknown
            temperature_celsius=temperature if temperature not in (None, "") else None,
            parent_location_id=self.browse_location_id,
        )
        for key in [
            "new_location__name",
            "new_location__storage_type",
            "new_location__temperature_celsius",
        ]:
            self.form_data.pop(key, None)
        self.is_creating_location = False
        self.form_data["location_id"] = location.id

    # -------------------------------------------------------------------------

    @property
    def section_states(self) -> dict[str, str]:
        """
        The state of each form section ("chemical", "batch", "location", and
        "container"), which sets its color in the form. Sections that are
        filled in are "done", the first section that is not is "active", and
        any after it are "waiting". The location and container sections'
        inputs are hidden while they are "waiting". These are only a guide for
        the user, and the full checks are in `check_form_for_create`. Only the
        create form has states.
        """
        if self.component_type != "create":
            return {}

        batch_mode = self.form_data.get("batch_mode")
        if batch_mode == "existing":
            is_batch_done = bool(self.form_data.get("batch_id"))
        elif batch_mode == "new":
            is_batch_done = self.is_new_batch_saved
        else:
            is_batch_done = False

        is_location_done = bool(self.form_data.get("location_id"))

        # the container section is only shown once the sections before it are
        # done, so it can't be done (or active) before them
        is_container_done = (
            self.is_chemical_done
            and is_batch_done
            and is_location_done
            and all(
                self.form_data.get(key) not in (None, "")
                for key in self.required_inputs
            )
        )

        states = {}
        is_active_found = False
        for section, is_done in [
            ("chemical", self.is_chemical_done),
            ("batch", is_batch_done),
            ("location", is_location_done),
            ("container", is_container_done),
        ]:
            if is_done:
                states[section] = "done"
            elif not is_active_found:
                states[section] = "active"
                is_active_found = True
            else:
                states[section] = "waiting"
        return states

    def check_form_for_create(self):
        self.check_required_inputs()

        self.check_chemical()

        # Batch
        if self.form_data.get("batch_mode") == "existing":
            batch = Batch.objects.filter(id=self.form_data.get("batch_id")).first()
            if not batch:
                self.form_errors.append(
                    "Select an existing batch, or choose to make a new batch."
                )
            # Batch totals are sums of the container amounts, so every
            # container of a batch must use the same units
            elif batch.amount_units and batch.amount_units != self.form_data.get(
                "amount_units"
            ):
                self.form_errors.append(
                    f"The selected batch is measured in '{batch.amount_units}', "
                    "so the container's amount must use the same units."
                )
        elif self.form_data.get("batch_mode") == "new":
            # the new batch's details are checked when it is saved
            if not self.is_new_batch_saved:
                self.form_errors.append("Save the new batch's details.")
        elif self.form_data.get("contents_mode"):
            self.form_errors.append(
                "Select an existing batch, or choose to make a new batch."
            )

        # Container
        initial_amount = self.form_data.get("initial_amount")
        if initial_amount not in (None, ""):
            try:
                is_positive = Decimal(str(initial_amount)) > 0
            except InvalidOperation:
                is_positive = False
            if not is_positive:
                self.form_errors.append(
                    "The container's amount must be greater than 0."
                )
        # Scanned barcodes must point to a single container
        barcode = self.form_data.get("barcode")
        if barcode and Container.objects.filter(barcode=str(barcode)).exists():
            self.form_errors.append(
                f"Another container already has the barcode '{barcode}'."
            )

    def unmount_for_create(self):
        self.update_form("current_amount", self.form_data["initial_amount"])
        super().unmount_for_create()

    def save_to_db_for_create(self):
        user_id = self.request.user.id

        with transaction.atomic():
            if self.form_data["batch_mode"] == "new":
                substance_id, mixture = self.save_chemical()

                batch_columns = {
                    key.removeprefix("batch__"): value
                    for key, value in self.form_data.items()
                    if key.startswith("batch__")
                }
                if batch_columns.get("expiration_date"):
                    batch_columns["expiration_date"] = timezone.make_aware(
                        datetime.fromisoformat(batch_columns["expiration_date"])
                    )
                batch = Batch.objects.create(
                    is_mixture=mixture is not None,
                    substance_id=substance_id,
                    mixture=mixture,
                    supplied_by_id=user_id,
                    amount_units=self.form_data["amount_units"],
                    **batch_columns,
                )
                # Batch numbers count the batches of each substance (or
                # mixture). They are set from the IDs once the batch exists,
                # so two batches made at once don't take the same number
                batch.batch_number = Batch.objects.filter(
                    substance_id=substance_id,
                    mixture=mixture,
                    id__lte=batch.id,
                ).count()
                batch.save(update_fields=["batch_number"])
                self.table_entry.batch = batch

                # The reagents used to make the new batch. Each one is logged
                # as material taken from its container, and its batch is
                # linked as a parent of the new batch
                parent_batch_ids = set()
                for container, amount in self.reagent_rows:
                    if not container and not amount:
                        continue  # blank rows are skipped
                    source_container = Container.get_by_barcode_or_id(container)
                    usage_log = UsageLog.objects.create(
                        source_container=source_container,
                        user_id=user_id,
                        amount_removed=Decimal(amount),
                        destination_batch=batch,
                    )
                    usage_log.deduct_from_container()
                    if source_container.batch_id:
                        parent_batch_ids.add(source_container.batch_id)
                batch.parent_batches.add(*parent_batch_ids)

            super().save_to_db_for_create()  # saves the container
            Batch.update_cached_columns([self.table_entry.batch_id])

    # -------------------------------------------------------------------------

    # UPDATE

    def check_form_for_update(self):
        # the create checks are only for registering new containers
        self.check_required_inputs()

    # -------------------------------------------------------------------------

    # ENTRY VIEW

    @classmethod
    def get_extra_entry_context(cls, request, table_entry: Container) -> dict:
        limit = 25

        usage_logs = table_entry.usage_logs.select_related(
            "source_container", "user", "destination_batch"
        )
        usage_logs__count = usage_logs.count()

        return {
            **BatchComponent.get_item_context(table_entry.batch),
            "location_path": (
                table_entry.location.get_path() if table_entry.location else []
            ),
            "usage_logs": usage_logs.order_by("-created_at", "-id")[:limit],
            "usage_logs__count": usage_logs__count,
            "usage_logs__truncated": usage_logs__count > limit,
        }

    # -------------------------------------------------------------------------

    @cached_property
    def location_options(self):
        # TODO: limit user/project-linked locations
        locations = (
            StorageLocation.objects.order_by("name").values_list("id", "name").all()
        )
        return [(id, name) for id, name in locations]
