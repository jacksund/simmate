# Project Management

--------------------------------------------------------------------------------

## About

The `project_management` app is a website dashboard for tracking project status, teams, and funding. Projects can be grouped with tags, and each user gets a wallet for tracking funding transactions between projects.

--------------------------------------------------------------------------------

## Installation

1. Add `project_management` to the list of installed Simmate apps with:
``` bash
simmate config add project_management
```

2. Update your database to include custom tables from the app:
``` shell
simmate database update
```

3. Start the website and go to `/apps/project_management/`:
``` bash
simmate website start
```

--------------------------------------------------------------------------------

## Sponsorships

Projects can pay for inventory requests (from the `inventory_management` app) through the `Sponsorship` table. Each sponsorship covers a `percent` of one request's cost, optionally limited to a `max_cost` in USD. A request can have many sponsors, as long as their percents add up to 100 or less.

Sponsorships can be added:

- in the "Sponsors" section when making an inventory request or request list, where the first sponsor added covers 100% by default
- from `/data/Sponsorship/new/`, for a single request (e.g. `REQ-123`) or every request of a request list
- in Python, with `Sponsorship.sponsor_requests`:

``` python
from simmate.apps.project_management.models import Sponsorship

Sponsorship.sponsor_requests(
    project_id=project.id,
    inventory_request_ids=[request.id for request in request_list.requests.all()],
    percent=50,
    max_cost=500,  # USD per request (optional)
)
```

A project's sponsorships are listed in the "Sponsored Requests" tab of its page, and a request's sponsors are listed on its page. The link is also available as a many-to-many relation (`project.sponsored_requests` and `inventory_request.sponsors`).

!!! note
    This app depends on `inventory_management` (e.g. for candidates and sponsorships), but never the other way around. The inventory app only shows sponsors when this app is installed.

--------------------------------------------------------------------------------
