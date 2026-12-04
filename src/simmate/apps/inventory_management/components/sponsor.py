from functools import cached_property

from django.apps import apps


class SponsorInput:
    """
    Adds an optional table of sponsors to the create forms of inventory
    requests and request lists. Each row is a project that pays a percent of
    every new request's cost (optionally up to a max cost), and the first row
    added pays for 100% by default. The project management app's tables are
    never imported here, and the table is hidden when that app is not
    installed.

    Components that use this should:
        - add `sponsor_post_data_mappings` to their `post_data_mappings`
        - call `check_sponsors` when the form is checked
        - call `sponsor_requests` in the same transaction that saves the
          requests
    """

    sponsor_post_data_mappings = {
        # each row of the sponsors table gives one entry to these lists. They
        # stay as str so that blank rows can be parsed
        "sponsor_project_ids": list[str],
        "sponsor_percents": list[str],
        "sponsor_max_costs": list[str],
    }

    @cached_property
    def sponsor_project_options(self) -> list[tuple[int, str]]:
        """
        The projects that can sponsor (i.e. pay for) new requests. This is
        empty when the project management app is not installed.
        """
        if not apps.is_installed("simmate.apps.project_management"):
            return []
        Project = apps.get_model("project_management", "Project")
        return list(Project.objects.order_by("name").values_list("id", "name"))

    @property
    def sponsor_rows(self) -> list[dict]:
        """
        The rows of the sponsors table, each with the `project_id`, `percent`,
        and `max_cost` as they were typed in.
        """
        return [
            dict(
                project_id=project_id,
                percent=percent.strip(),
                max_cost=max_cost.strip(),
            )
            for project_id, percent, max_cost in zip(
                self.form_data.get("sponsor_project_ids", []),
                self.form_data.get("sponsor_percents", []),
                self.form_data.get("sponsor_max_costs", []),
            )
        ]

    def add_sponsor(self):
        # the first sponsor pays for all of each request by default
        percent = "" if self.sponsor_rows else "100"
        self.form_data.setdefault("sponsor_project_ids", []).append("")
        self.form_data.setdefault("sponsor_percents", []).append(percent)
        self.form_data.setdefault("sponsor_max_costs", []).append("")

    def remove_sponsor(self, index: int):
        self.form_data["sponsor_project_ids"].pop(index)
        self.form_data["sponsor_percents"].pop(index)
        self.form_data["sponsor_max_costs"].pop(index)

    def check_sponsors(self):
        rows = self.sponsor_rows
        if not rows:
            return

        if not all(row["project_id"] and row["percent"] for row in rows):
            self.form_errors.append(
                "Each sponsor needs a project and a percent (or remove the empty rows)."
            )
            return

        project_ids = [row["project_id"] for row in rows]
        if len(set(project_ids)) < len(project_ids):
            self.form_errors.append("Each project can only be a sponsor once.")

        # the same checks as the sponsorship form (e.g. the percent is between
        # 0 and 100). There are no requests yet, so the totals are checked here
        Sponsorship = apps.get_model("project_management", "Sponsorship")
        for number, row in enumerate(rows, start=1):
            for error in Sponsorship.check_sponsorships(
                project_id=row["project_id"],
                inventory_request_ids=[],
                percent=row["percent"],
                max_cost=row["max_cost"],
            ):
                self.form_errors.append(f"Sponsor {number}: {error}")

        total = sum(float(row["percent"]) for row in rows)
        if total > 100:
            self.form_errors.append(
                f"The sponsors' percents add up to {total:g}%, which is over 100%."
            )

    def sponsor_requests(self, inventory_request_ids: list[int]):
        """
        Saves a sponsorship of each new request for every row of the sponsors
        table. The sponsors are not a column of any inventory table, so this
        should be called in the same transaction that saves the requests.
        Sponsors can also be changed (or more added) later from the project
        management app.
        """
        rows = self.sponsor_rows
        if not rows:
            return
        Sponsorship = apps.get_model("project_management", "Sponsorship")
        for row in rows:
            Sponsorship.sponsor_requests(
                project_id=row["project_id"],
                inventory_request_ids=inventory_request_ids,
                percent=row["percent"],
                max_cost=row["max_cost"],
                added_by=self.request.user,
            )
