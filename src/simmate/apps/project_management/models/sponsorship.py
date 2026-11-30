from collections import defaultdict
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from simmate.apps.inventory_management.models import InventoryRequest
from simmate.database.core import DatabaseTable, table_column


class Sponsorship(DatabaseTable):
    """
    A project paying toward an inventory request (e.g. a target to make or an
    item to buy). Requests can have many sponsors, each covering a `percent`
    of the cost, which is optionally limited to a `max_cost`.

    This is the link table behind `Project.sponsored_requests`. Available from
    a project via `sponsorships` and from an inventory request via
    `sponsorships` (or `sponsors` for the projects themselves).

    Sponsorships should be made with `sponsor_requests`, which checks that no
    request is sponsored for more than 100% in total.
    """

    class Meta:
        db_table = "project_management__sponsorships"
        unique_together = [("project", "inventory_request")]

    id_prefix = "SPON"
    """
    The static prefix of every sponsorship's `display_id` (e.g. "SPON-123").
    """

    # -------------------------------------------------------------------------

    project = table_column.ForeignKey(
        "Project",
        on_delete=table_column.PROTECT,
        related_name="sponsorships",
    )
    """
    The project that is paying.
    """

    inventory_request = table_column.ForeignKey(
        "inventory_management.InventoryRequest",
        on_delete=table_column.CASCADE,
        related_name="sponsorships",
    )
    """
    The request that is being paid for.
    """

    # -------------------------------------------------------------------------

    percent = table_column.DecimalField(max_digits=5, decimal_places=2)
    """
    The share of the request's cost that the project pays (greater than 0 and
    at most 100). All sponsorships of a request add up to 100 or less.
    """

    max_cost = table_column.DecimalField(
        max_digits=16,
        decimal_places=2,
        blank=True,
        null=True,
    )
    """
    The most that the project will pay toward the request, in USD. Leave
    empty for no limit.
    """

    comments = table_column.TextField(blank=True, null=True)
    """
    Any notes about the sponsorship, such as a budget code or why the project
    is paying.
    """

    added_by = table_column.ForeignKey(
        User,
        on_delete=table_column.SET_NULL,
        related_name="sponsorships_added",
        blank=True,
        null=True,
    )
    """
    The user that added this sponsorship.
    """

    # -------------------------------------------------------------------------

    @classmethod
    def get_web_queryset(cls):
        # the project's leaders are used to check who can edit each row
        return cls.objects.select_related(
            "project",
            "inventory_request__substance",
            "inventory_request__mixture",
            "added_by",
        ).prefetch_related("project__leaders")

    @classmethod
    def check_sponsorships(
        cls,
        project_id: int,
        inventory_request_ids: list[int],
        percent: Decimal | float,
        max_cost: Decimal | float | None = None,
        exclude_id: int | None = None,
    ) -> list[str]:
        """
        Checks a project sponsoring each of the given inventory requests, which
        is used both when adding sponsorships and when editing one.

        Args:
            project_id: The ID of the project that is paying.
            inventory_request_ids: The IDs of the requests to sponsor.
            percent: The share of each request's cost that the project pays.
            max_cost: The most that the project will pay toward each request.
            exclude_id: The ID of a sponsorship to leave out of the checks
                (e.g. the one that is being edited).

        Returns:
            The error messages, which is empty if everything is valid (e.g.
            the percent is valid and no request goes over 100% in total).
        """
        project_id = int(project_id)
        percent = Decimal(str(percent))
        max_cost = Decimal(str(max_cost)) if max_cost not in [None, ""] else None

        errors = []
        if not 0 < percent <= 100:
            errors.append("The percent must be greater than 0 and at most 100.")
        if max_cost is not None and max_cost < 0:
            errors.append("The max cost can't be negative.")

        # the percent that each request is already sponsored for, and the
        # requests that this project already sponsors
        totals = defaultdict(Decimal)
        already_sponsored = set()
        for request_id, sponsor_id, existing_percent in (
            cls.objects.filter(inventory_request_id__in=inventory_request_ids)
            .exclude(id=exclude_id)
            .values_list("inventory_request_id", "project_id", "percent")
        ):
            totals[request_id] += existing_percent
            if sponsor_id == project_id:
                already_sponsored.add(request_id)

        for request_id in inventory_request_ids:
            display_id = f"{InventoryRequest.id_prefix}-{request_id}"
            if request_id in already_sponsored:
                errors.append(f"{display_id} is already sponsored by this project.")
            elif totals[request_id] + percent > 100:
                errors.append(
                    f"{display_id} is already sponsored for "
                    f"{float(totals[request_id]):g}% by others, so another "
                    f"{float(percent):g}% would go over 100%."
                )
        return errors

    @classmethod
    def sponsor_requests(
        cls,
        project_id: int,
        inventory_request_ids: list[int],
        percent: Decimal | float = 100,
        max_cost: Decimal | float | None = None,
        added_by: User | None = None,
        comments: str | None = None,
    ) -> list["Sponsorship"]:
        """
        Adds a project as a sponsor of each of the given inventory requests.
        This is the single entry point for making sponsorships (e.g. from a
        request's form, a request list's form, or the sponsorship form).

        Every request is checked first, so either all of the sponsorships are
        made or none are.

        Args:
            project_id: The ID of the project that is paying.
            inventory_request_ids: The IDs of the requests to sponsor.
            percent: The share of each request's cost that the project pays.
            max_cost: The most that the project will pay toward each request,
                in USD. Leave as None for no limit.
            added_by: The user that is adding the sponsorships.
            comments: Notes to add to each sponsorship.

        Returns:
            The new sponsorships.

        Raises:
            ValidationError: with all of the messages, if the percent or
                max_cost is invalid, or if any request already has this
                project as a sponsor or would go over 100% in total.
        """
        inventory_request_ids = sorted({int(i) for i in inventory_request_ids})
        errors = cls.check_sponsorships(
            project_id=project_id,
            inventory_request_ids=inventory_request_ids,
            percent=percent,
            max_cost=max_cost,
        )
        if errors:
            raise ValidationError(errors)

        max_cost = Decimal(str(max_cost)) if max_cost not in [None, ""] else None
        return cls.objects.bulk_create(
            [
                cls(
                    project_id=project_id,
                    inventory_request_id=request_id,
                    percent=percent,
                    max_cost=max_cost,
                    comments=comments or None,
                    added_by=added_by,
                )
                for request_id in inventory_request_ids
            ]
        )
