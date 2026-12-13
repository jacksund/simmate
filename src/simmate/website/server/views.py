import importlib
from contextlib import suppress

from allauth.account.models import EmailAddress
from allauth.account.utils import filter_users_by_email
from django import forms
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db.models import F
from django.shortcuts import redirect, render

from simmate.apps.aflow.models import AflowStructure
from simmate.apps.cod.models import CodStructure
from simmate.apps.jarvis.models import JarvisStructure
from simmate.apps.materials_project.models import MatprojStructure
from simmate.apps.oqmd.models import OqmdStructure
from simmate.config import settings
from simmate.website.core.dashboard import (
    get_default_widgets,
    get_platform_pulse,
    get_quick_actions,
    get_widget_catalog,
)
from simmate.website.core.models import ApiToken
from simmate.website.data_explorer.forms import ChemicalSystemForm
from simmate.website.utils import get_website_apps

# -----------------------------------------------------------------------------

# this section is wacky because we want to dynamically set the home and profile
# fxn/views using either a default or some env variable (which allows people
# to override it)


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]
        labels = {
            "first_name": "First Name",
            "last_name": "Last Name",
            "email": "Email",
        }
        help_texts = {
            "username": (
                "You'll sign in with this username. "
                "Letters, digits, and @/./+/-/_ only."
            ),
        }

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean_username(self) -> str:
        username = self.cleaned_data["username"]
        # allauth treats usernames as case-insensitive, so "Jack" and "jack" clash
        is_taken = (
            User.objects.filter(username__iexact=username)
            .exclude(pk=self.instance.pk)
            .exists()
        )
        if is_taken:
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_email(self) -> str:
        email = self.cleaned_data["email"]
        # this also checks allauth's EmailAddress table, which holds the emails
        # from social logins
        if email and any(
            user.pk != self.instance.pk for user in filter_users_by_email(email)
        ):
            raise forms.ValidationError(
                "This email is already used by another account."
            )
        return email


@login_required
def profile_default_view(request):
    if request.method == "POST":
        profile_form = ProfileForm(request.POST, instance=request.user)
        if profile_form.is_valid():
            user = profile_form.save()
            # allauth keeps its own copy of emails (used for password resets and
            # uniqueness checks), so swap the old address for the new one
            if "email" in profile_form.changed_data:
                EmailAddress.objects.filter(user=user).delete()
                if user.email:
                    EmailAddress.objects.create(
                        user=user,
                        email=user.email.lower(),
                        primary=True,
                        verified=False,
                    )
            return redirect("profile")
        # the invalid form still copied its values onto the user, so undo that
        # before rendering the page (the form keeps what was typed)
        request.user.refresh_from_db()
    else:
        profile_form = ProfileForm(instance=request.user)

    notifications = request.user.notifications.all().order_by("-created_at")

    # Grouping logic: we group by notification_type
    # We only group UNREAD notifications. Read ones are just listed.
    from collections import defaultdict

    unread_notifications = notifications.filter(is_read=False)
    grouped_unread = defaultdict(list)
    for n in unread_notifications:
        grouped_unread[n.notification_type].append(n)

    from simmate.database import workflow_results

    calc_models = [
        workflow_results.BandStructureCalc,
        workflow_results.DensityofStatesCalc,
        workflow_results.DiffusionAnalysis,
        workflow_results.Dynamics,
        workflow_results.PopulationAnalysis,
        workflow_results.Relaxation,
        workflow_results.StagedRelaxStatic,
        workflow_results.StagedWorkflow,
        workflow_results.StaticEnergy,
    ]
    user_calcs = []
    for model in calc_models:
        with suppress(Exception):
            # grab the most recent 10 from each to avoid huge queries
            calcs = list(
                model.objects.filter(submitted_by=request.user)
                .only("id", "run_id", "workflow_name", "status", "updated_at")
                .order_by("-updated_at")[:10]
            )
            user_calcs += calcs
    user_calcs.sort(key=lambda x: x.updated_at, reverse=True)
    user_calcs = user_calcs[:50]

    # users get an API key the first time they open their profile
    api_token, _ = ApiToken.objects.get_or_create(user=request.user)

    context = {
        "notifications": notifications,
        "grouped_unread": dict(grouped_unread),
        "user_calcs": user_calcs,
        "api_key": api_token.key,
        "profile_form": profile_form,
        "breadcrumbs": [request.user.username],
    }
    template = "account/profile.html"
    return render(request, template, context)


@login_required
def mark_notifications_as_read(request):
    request.user.notifications.filter(is_read=False).update(is_read=True)
    return redirect("profile")


@login_required
def profile(request):
    if not settings.website.profile_view:
        return profile_default_view(request)  # This is the function above
    else:
        # we assume the view is named "profile" inside this module
        profile_module = importlib.import_module(settings.website.profile_view)
        profile_view = profile_module.profile
        return profile_view(request)


def home_default_view(request):
    # The default homepage is a bulk query for crystal structures. For internal
    # websites, a different homepage (e.g. a chatbot) is used instead.

    # The home page is also an html "form" because users submit queries from
    # here. So we need to handle form submissions properly.

    # first check if the webpage is accessed via a POST method
    if request.method == "POST":
        # if it is, that means a user is trying to submit a query
        # let's grab the data and validate it before running the query
        form = ChemicalSystemForm(request.POST)
        # see if all of the data is valid
        if form.is_valid():
            # grab the cleaned data from the form
            cleaned_data = form.cleaned_data

            # check which databases the user wants to search and collect the
            # proper models into a list that we query with below
            databases_to_search = []
            for database, database_model in (
                ("aflow", AflowStructure),
                ("cod", CodStructure),
                ("jarvis", JarvisStructure),
                ("materials_project", MatprojStructure),
                ("oqmd", OqmdStructure),
            ):
                # if the user requested this database, the value will be true
                if cleaned_data[database]:
                    databases_to_search.append(database_model)

            # Note, this value is converted to a list of systems once cleaned.
            chemical_systems = cleaned_data["chemical_system"]

            # now go through each database, search for the requested system
            # and then pool them all together. We limit each database to 50
            # results. Note the += below means we compile into a single list
            structures = []
            nstructures_possible = 0
            for database_model in databases_to_search:
                # Now we can make the query! We also dont want to load the
                # structure json -- so that everything runs faster.
                search_results = database_model.objects.filter(
                    chemical_system__in=chemical_systems
                ).defer("structure")

                # if the database provides the hull energy, we want to sort
                # the structures by that (putting highest priority on stable ones)
                if hasattr(database_model, "energy_above_hull"):
                    # if there isn't a hull energy value, place these last
                    search_results = search_results.order_by(
                        F("energy_above_hull").asc(nulls_last=True)
                    )

                # now add the search results to the output
                # for performance, we limit each database to 50 structures
                structures += search_results.all()[:50]

                # We also tell the user how many results are possible if there
                # wasn't any limit on the structures returned
                nstructures_possible += database_model.objects.filter(
                    chemical_system__in=chemical_systems,
                ).count()

    # if the page is grabbed via a 'GET' method, send an empty form
    else:
        # otherwise we are giving an empty form and no result structures
        form = ChemicalSystemForm()
        structures = None
        nstructures_possible = None

    # now let's put the data and template together to send the user
    context = {
        "chemical_system_form": form,
        "structures": structures,
        "nstructures_possible": nstructures_possible,
        "page_title": "The Simmate Website",
        "breadcrumbs": ["Home"],
    }
    template = "core/home.html"
    return render(request, template, context)


def home(request):
    if not settings.website.home_view:
        return home_default_view(request)  # This is the function above
    else:
        # we assume the view is named "home" inside this module
        home_module = importlib.import_module(settings.website.home_view)
        home_view = home_module.home
        return home_view(request)


# -----------------------------------------------------------------------------


def loginstatus(request):
    context = {"breadcrumbs": ["Login Status"]}
    template = "account/loginstatus.html"
    return render(request, template, context)


def permission_denied(request):
    raise PermissionDenied


def apps(request):
    extra_apps = [
        {
            "verbose_name": app["config"].verbose_name,
            "url_prefix": app["url_prefix"],
            "description_short": app["config"].description_short,
            "card_template": getattr(app["config"], "app_card_template", None),
        }
        for app in get_website_apps()
        if not getattr(app["config"], "hide_in_website", False)
    ]
    context = {
        "extra_apps": extra_apps,
        "breadcrumbs": ["Apps"],
    }
    template = "core/apps.html"
    return render(request, template, context)


def about(request):
    context = {"breadcrumbs": ["About"]}
    template = "core/about.html"
    return render(request, template, context)


def contact(request):
    context = {"breadcrumbs": ["Extras"]}
    template = "core/contact.html"
    return render(request, template, context)


def pricing(request):
    context = {"breadcrumbs": ["Pricing"]}
    template = "core/pricing.html"
    return render(request, template, context)


def faqs(request):
    context = {"breadcrumbs": ["FAQs"]}
    template = "core/faqs.html"
    return render(request, template, context)


def dashboard_default_view(request):
    """
    Default personal dashboard: a board of widgets showing what needs the
    signed-in user's attention, their runs, projects, and notifications, plus
    a compact summary of each app. Currently uses placeholder data (see
    `simmate.website.core.dashboard`).
    """
    widgets = get_default_widgets() if request.user.is_authenticated else []
    context = {
        "page_title": "Dashboard",
        "breadcrumbs": ["Dashboard"],
        "summary_cards": get_platform_pulse(),
        "quick_actions": get_quick_actions(),
        # the board has a wide main column and a narrow side column
        "main_widgets": [w for w in widgets if w["column"] == "main"],
        "side_widgets": [w for w in widgets if w["column"] == "side"],
        "widget_catalog": get_widget_catalog([w["key"] for w in widgets]),
    }
    template = "core/dashboard.html"
    return render(request, template, context)


def dashboard(request):
    if not settings.website.dashboard_view:
        return dashboard_default_view(request)
    else:
        dashboard_module = importlib.import_module(settings.website.dashboard_view)
        dashboard_view = dashboard_module.dashboard
        return dashboard_view(request)
