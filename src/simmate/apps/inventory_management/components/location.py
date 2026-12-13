from ..models import StorageLocation
from .dashboard import InventoryDashboardComponent


class LocationInput:
    """
    Adds a storage location picker to a form, where the user browses the
    storage locations like folders, and selects one or adds a new one. This is
    used by the "Register Container" form and the forms of lab devices, along
    with the `inventory_management/for_form/location_input.html` template.

    The selected location is stored as the form's `location_id`, which is None
    when nothing is selected. Inputs for new locations are prefixed with
    "new_location__" so that they are not mistaken for columns of the form's
    table.

    Components should add `location_post_data_mappings` to their
    `post_data_mappings`.
    """

    location_post_data_mappings = {
        # can otherwise be parsed to an int (e.g. a room named "101")
        "new_location__name": str,
    }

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
        self.form_data["location_id"] = None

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
