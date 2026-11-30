from functools import cached_property

from django.apps import apps


class SponsorInput:
    """
    Adds an optional "Sponsor" input to the create form of inventory requests,
    which is a project that pays for 100% of each new request. The project
    management app's tables are never imported here, and the input is hidden
    when that app is not installed.
    """

    @cached_property
    def sponsor_project_id_options(self) -> list[tuple[int, str]]:
        """
        The projects that can sponsor (i.e. pay for) new requests. This is
        empty when the project management app is not installed.
        """
        if not apps.is_installed("simmate.apps.project_management"):
            return []
        Project = apps.get_model("project_management", "Project")
        return list(Project.objects.order_by("name").values_list("id", "name"))

    def sponsor_requests(self, inventory_request_ids: list[int]):
        """
        Saves a sponsorship for each of the new requests, if a sponsor was
        given. The sponsor is not a column of any inventory table, so this
        should be called in the same transaction that saves the requests. Its
        percent and limit can be changed (and more sponsors added) from the
        project management app.
        """
        sponsor_project_id = self.form_data.get("sponsor_project_id")
        if not sponsor_project_id:
            return
        Sponsorship = apps.get_model("project_management", "Sponsorship")
        Sponsorship.sponsor_requests(
            project_id=sponsor_project_id,
            inventory_request_ids=inventory_request_ids,
            added_by=self.request.user,
        )
