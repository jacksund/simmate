import os
from functools import cached_property
from pathlib import Path

import yaml

import simmate
from simmate import website  # needed to specify location of built-in apps
from simmate.utils import (
    deep_update,
    dotdict,
    get_directory,
    logger,
    str_to_datatype,
)


class SimmateSettings:
    """
    Configures Simmate settings
    """

    # -------------------------------------------------------------------------

    @cached_property
    def final_settings(self) -> dict:
        """
        The final settings built from user-supplied settings and all defaults
        """
        return deep_update(
            default_dict=self.default_settings.copy(),
            override_dict=self.user_settings.copy(),
        )

    def __getattr__(self, name: str):
        """
        Makes all settings accessible as properties.

        This handles how `getattr(self, "example")` or `self.example` behaves
        when `example` is not actually defined.
        """
        if name not in self.final_settings:
            raise Exception(f"Unknown property or setting: {name}")

        setting = self.final_settings.get(name, None)

        # if the property accessed is a dictionary, then we make it a dotdict
        # so that we can perform recursive dot access
        if isinstance(setting, dict):
            return dotdict(setting)
        else:
            return setting

    def reload(self):
        """
        Forgets all cached settings, so the next access re-reads them (e.g. after
        the settings file was edited by the desktop app).

        Note, this does not affect Django settings that were already loaded in
        this process.
        """
        for name, attribute in vars(type(self)).items():
            # the config directory is set by an env var, not the settings file
            if isinstance(attribute, cached_property) and name not in [
                "config_directory",
                "django_directory",
            ]:
                self.__dict__.pop(name, None)

    def show_settings(self, user_only: bool = False):
        """
        Takes the final simmate settings and prints them in a yaml format that is
        easier to read.
        """
        settings_to_print = self.final_settings if not user_only else self.user_settings
        print(yaml.dump(settings_to_print))

    def write_settings(self, filename: Path = None, settings: dict = "final"):
        """
        Writes simmate settings to a yaml file.
        Settings can be a dictionary, "final", or "user".
        """
        if not filename:
            filename = self.config_directory / "settings.yaml"

        if settings == "final":
            settings = self.final_settings
        elif settings == "user":
            settings = self.user_settings
        else:
            assert isinstance(settings, dict)  # bug check

        logger.info(f"Writing settings to: '{filename}'")
        with filename.open("w") as file:
            content = yaml.dump(settings)
            file.write(content)

    def write_updated_settings(self, updates: dict):
        """
        For the convenience of beginners, some `simmate config` commands
        are to update specific settings. This writes updates to the currently
        used settings file
        """

        # updates are only allowed if we have yaml config. This is bc we dont
        # want to set environment variables perminantly via Simmate.
        if self.settings_source == "environment variables":
            raise Exception(
                "Updating your Simmate settings is only allowed when using"
                f"a YAML config. You are using {self.settings_source}."
            )

        logger.info("Updating the following settings:\n")
        print(yaml.dump(updates))

        final_user_settings = deep_update(self.user_settings, updates)
        self.write_settings(
            filename=self.settings_file,
            settings=final_user_settings,
        )

    def add_apps_and_update(self, apps: list):
        """
        Given a list of app names (via python path to Config), it adds these
        the currently registered apps. This utility ensures no duplicates are
        added, and that default settings are not lost.
        """
        current_apps = self.final_settings["apps"]
        final_apps = current_apps.copy()
        for app in apps:
            if app not in final_apps:
                final_apps.append(app)
        # BUG: Is order of the apps important for some...?
        self.write_updated_settings(updates={"apps": final_apps})

    # -------------------------------------------------------------------------

    @cached_property
    def default_settings(self) -> dict:
        """
        The default settings for Simmate.

        Note that some of these settings (such as the database name) are
        determined dynamically, so default may vary across different
        simmate installations.

        Further, some settings update the default for others. An example of this
        is `use_docker` for Quantum Espresso, which will also change the
        `default_command` for this app.
        """
        return {
            "version": simmate.__version__,
            "django_settings": {},
            "apps": [
                "simmate.apps.configs.AflowConfig",
                "simmate.apps.configs.BaderConfig",
                "simmate.apps.configs.BcpcConfig",
                "simmate.apps.configs.CasRegistryConfig",
                "simmate.apps.configs.ChemblConfig",
                "simmate.apps.configs.ChemspaceConfig",
                "simmate.apps.configs.CodConfig",
                "simmate.apps.configs.EmoleculesConfig",
                "simmate.apps.configs.EnamineConfig",
                "simmate.apps.configs.EppoGdConfig",
                "simmate.apps.configs.EthereumConfig",
                "simmate.apps.configs.EvolutionConfig",
                "simmate.apps.configs.JarvisConfig",
                "simmate.apps.configs.LabAutomationConfig",
                "simmate.apps.configs.MaterialsProjectConfig",
                "simmate.apps.configs.OqmdConfig",
                "simmate.apps.configs.PdbConfig",
                "simmate.apps.configs.PpdbConfig",
                "simmate.apps.configs.PriceCatalogConfig",
                "simmate.apps.configs.PubchemConfig",
                "simmate.apps.configs.QuantumEspressoConfig",
                "simmate.apps.configs.VaspConfig",
            ],
            "extra_django_apps": [],
            "database": self._default_database,
            "postgres_rdkit_extension": False,
            "scratch_dir": Path.cwd(),
            "client": {
                "host": "http://127.0.0.1:8000",
                "api_key": None,
            },
            # The Simmate server the desktop app connects to (for its API workers
            # and chatbot)
            "desktop": {
                "api_host": "https://simmate.org",
                "api_key": None,
            },
            "website": {
                # Sometimes we lock down the website to registered/approved users.
                # By default, we allow anonymous users to explore because this makes things like
                # REST API calls much easier for them. In special cases, such as industry, we
                # ONLY let users sign in via a specific allauth endpoint. An example of this
                # is a company limiting users to those approved via their Microsoft auth.
                "require_login": False,
                "require_login_internal": False,
                "require_login_exceptions": [],
                "login_message": None,
                "social_oauth": {
                    "google": {"client_id": None, "secret": None},
                    "microsoft": {
                        "client_id": None,
                        "secret": None,
                        "tenant": "organizations",
                    },
                    "github": {"client_id": None, "secret": None},
                },
                # These allow server maintainers to override the homepage, profile, and dashboard views, which
                # is important if they involve loading custom apps/models for their templates.
                "home_view": None,
                "profile_view": None,
                "dashboard_view": None,
                # Default is for local use, where no redistribution is happening.
                # Any public server MUST have this set to True.
                "lock_data_redistribution": True,
                "data": {
                    "Project Management": [
                        "simmate.apps.project_management.components.ProjectComponent",
                        "simmate.apps.project_management.components.ProjectComponentComponent",
                        "simmate.apps.project_management.components.LeaderboardComponent",
                        "simmate.apps.project_management.components.TagComponent",
                        "simmate.apps.project_management.components.CandidateComponent",
                        "simmate.apps.project_management.components.MatchupComponent",
                        "simmate.apps.project_management.components.SponsorshipComponent",
                    ],
                    "Inventory Management": [
                        "simmate.apps.inventory_management.components.SubstanceComponent",
                        "simmate.apps.inventory_management.components.MixtureComponent",
                        "simmate.apps.inventory_management.components.BatchComponent",
                        "simmate.apps.inventory_management.components.ContainerComponent",
                        "simmate.apps.inventory_management.components.UsageLogComponent",
                        "simmate.apps.inventory_management.components.InventoryRequestComponent",
                        "simmate.apps.inventory_management.components.InventoryRequestListComponent",
                        "simmate.apps.inventory_management.components.StorageLocationComponent",
                    ],
                    "Lab Automation": [
                        "simmate.apps.lab_automation.components.StirringHotPlateComponent",
                    ],
                    "Crystalline Catalogs": [
                        "simmate.apps.aflow.components.AflowPrototypeComponent",
                        "simmate.apps.aflow.components.AflowStructureComponent",
                        "simmate.apps.cod.components.CodStructureComponent",
                        "simmate.apps.jarvis.components.JarvisStructureComponent",
                        "simmate.apps.materials_project.components.MatprojStructureComponent",
                        "simmate.apps.oqmd.components.OqmdStructureComponent",
                    ],
                    "Molecular Catalogs": [
                        "simmate.apps.bcpc.components.BcpcIsoPesticideComponent",
                        "simmate.apps.cas_registry.components.CasRegistryMoleculeComponent",
                        "simmate.apps.chembl.components.ChemblMoleculeComponent",
                        "simmate.apps.chemspace.components.ChemSpaceFreedomSpaceMoleculeComponent",
                        "simmate.apps.emolecules.components.EmoleculesMoleculeComponent",
                        "simmate.apps.enamine.components.EnamineRealMoleculeComponent",
                        "simmate.apps.pdb.components.PdbLigandComponent",
                        "simmate.apps.ppdb.components.PpdbMoleculeComponent",
                        "simmate.apps.pubchem.components.PubChemCompoundComponent",
                    ],
                    "Workflow Results": [
                        "simmate.website.workflow_explorer.components.StagedRelaxStaticComponent",
                        "simmate.website.workflow_explorer.components.StaticEnergyComponent",
                        "simmate.website.workflow_explorer.components.RelaxationComponent",
                        "simmate.website.workflow_explorer.components.PopulationAnalysisComponent",
                        "simmate.website.workflow_explorer.components.DensityofStatesCalcComponent",
                        "simmate.website.workflow_explorer.components.BandStructureCalcComponent",
                        "simmate.website.workflow_explorer.components.DiffusionAnalysisComponent",
                        "simmate.website.workflow_explorer.components.DynamicsComponent",
                        "simmate.apps.evolution.components.FixedCompositionSearchComponent",
                        "simmate.apps.evolution.components.VariableNsitesCompositionSearchComponent",
                        "simmate.apps.evolution.components.ChemicalSystemSearchComponent",
                    ],
                    "Business and Finance": [
                        "simmate.apps.price_catalog.components.PricedItemComponent",
                        "simmate.apps.project_management.components.WalletComponent",
                        "simmate.apps.project_management.components.TransactionComponent",
                        "simmate.apps.ethereum.components.EthereumWalletComponent",
                        "simmate.apps.ethereum.components.EthereumTransactionComponent",
                    ],
                    "Compute Resources": [
                        "simmate.website.compute_management.components.WorkItemComponent",
                        "simmate.website.compute_management.components.SimmateWorkerComponent",
                    ],
                    "Other": [
                        "simmate.apps.eppo_gd.components.EppoCodeComponent",
                        "simmate.website.core.components.SpacegroupComponent",
                    ],
                    "HIDDEN": [
                        "simmate.website.core.components.WebsitePageVisitComponent",
                        "simmate.apps.chembl.components.ChemblAssayResultComponent",
                        "simmate.apps.chembl.components.ChemblDocumentComponent",
                        "simmate.apps.emolecules.components.EmoleculesSupplierOfferComponent",
                        "simmate.apps.evolution.components.SteadystateSourceComponent",
                        "simmate.apps.lab_automation.components.StirringHotPlateReadingComponent",
                        "simmate.apps.price_catalog.components.PricePointComponent",
                        "simmate.website.workflow_explorer.components.IonicStepComponent",
                        "simmate.website.workflow_explorer.components.MigrationHopComponent",
                        "simmate.website.workflow_explorer.components.MigrationImageComponent",
                        "simmate.website.workflow_explorer.components.DynamicsIonicStepComponent",
                    ],
                },
                # django extras
                "log_sql": False,
                "debug": False,
                "allowed_hosts": ["127.0.0.1", "localhost", "testserver"],
                # sets STATICFILES_STORAGE to ManifestStaticFilesStorage for prod setups
                "static_file_hashes": False,
                # BUG-FIX: ajax requests sometimes come from the server-side httproute
                # (url for k8s) or a nginx load balancer. To get past a 403 forbidden
                # result, we need to sometimes specify allowed origins for csrf.
                "csrf_trusted_origins": ["http://localhost"],
                # We don't use get_random_secret_key() to make local testing easier
                # from django.core.management.utils import get_random_secret_key
                # But our prod setups replace this key.
                "secret_key": "pocj6cunub4zi31r02vr5*5a2c(+_a0+(zsswa7fmus^o78v)r",
                # Settings for sending automated emails.
                # For example, this can be set up for GMail by...
                #   1. enabling IMAP (in gmail settings)
                #   2. Having 2-factor auth turned on
                #   3. Adding an App Password (in account settings)
                "email": {
                    "backend": "django.core.mail.backends.smtp.EmailBackend",  # this is the default
                    "host": "smtp.gmail.com",  # or outlook.office365.com
                    "port": 587,
                    "use_tls": False,
                    "host_user": "",
                    "host_password": "",
                    "from_email": "simmate.team@gmail.com",
                    "timeout": 5,
                    "subject_prefix": "[Simmate] ",
                    "account_verification": "none",  # when creating new accounts
                },
                # whether to use ChemDraw.js or the free/open-source fallback Ketcher.
                # Note, chemdraw_js requires providing static files + license
                "chemdraw_js": False,
                # whether to use the username or first+last name when displaying
                # users accross the website, such as in option menus
                "user_format": "username",
                # whether to show finance-related features in the web UI
                # (e.g. balances, pricing links, etc.)
                "show_finances": False,
                # To prevent crazy joins, we can limit the number of double-underscores
                # (which indicate a join or field lookup) in a filter.
                # Example: `user__first_name__isnull` has 2 double-underscores.
                # `a__b__c__d` has 3. A value of None means no limit.
                "max_filter_joins": None,
                # Whether to allow API workers to pickup and carry out jobs
                # options: False, 'superuser-only', 'staff-only', 'all-users'
                "enable_api_workers": False,
            },
            # app-specific configs
            # TODO: consider moving these to the respective apps
            "bader": {
                "default_command": "bader CHGCAR",
                "docker": {
                    "enable": False,
                    "image": f"docker.io/jacksund/bader:v{simmate.__version__}",
                },
            },
            "cas_registry": {
                # access is free for non-commercial use:
                # https://www.cas.org/services/commonchemistry-api
                "api_key": None,
            },
            "chatbot": {
                "provider": None,
                "model": None,
                # For chatbot to access simmate database.
                # Make sure this is a read-only user & limited access!
                # format as: "postgresql://user:password@host:port/db_name"
                "sql_uri": None,
                # anything else is used as a kwarg to init the llm client.
                # For example:
                # "endpoint": None,
                # "api_key": None,
                # "version": None,
            },
            "chemspace": {
                "mode": "ftp",  # or s3
                "datastore_dir": self.config_directory
                / "datastore"
                / "chemspace_freedom_4",
                "s3": {
                    "url": None,
                    "access_key": None,
                    "secret_key": None,
                    "buckets": {},  # use the format {'bucket_name': 'prefix'}
                },
                "ftp": {
                    # There is a free community-wide account here:
                    # https://chem-space.com/dld-file/freedom%20space/i/freedom-space/Freedom_Space_4.0.pdf
                    "host": None,
                    "user": None,
                    "password": None,
                },
            },
            "emolecules": {
                "file_server": None,
                "user": None,
                "password": None,
            },
            "ethereum": {
                "addresses": {},
                "backend": "alchemy",
                "alchemy": {
                    "api_key": None,
                },
                "etherscan": {
                    "api_key": None,
                },
            },
            "lab_automation": {
                # The wiring of each hot plate run from this computer, keyed by
                # its name (e.g. "Hotplate 1"). For example:
                #   {"Hotplate 1": {"stirrer_pins": [23, 24], "heater_pin": 16}}
                "hotplates": {},
                # Hot plate readings older than this many days are moved out of
                # the database and into monthly parquet files every night (see
                # `StirringHotPlateReading.archive_old`). None keeps them all.
                "archive_readings_after_days": None,
            },
            "materials_project": {
                "api_key": None,
            },
            "project_management": {
                # single-pick application areas. Override this list in your
                # settings file to fit your company/lab
                "discipline_options": [
                    "Batteries & Energy Storage",
                    "Photovoltaics",
                    "Catalysis",
                    "Hydrogen & Fuel Cells",
                    "Carbon Capture",
                    "Semiconductors & Electronics",
                    "Magnetic & Quantum Materials",
                    "Polymers",
                    "Coatings & Corrosion",
                    "Alloys & Structural Materials",
                    "Membranes & Separations",
                    "Pharmaceuticals",
                    "Agrochemicals",
                    "Flavors, Fragrances & Consumer Products",
                    "Biomaterials",
                    "Environmental Chemistry",
                    "Methods & Software",
                    "Shared Resources & Infrastructure",
                    "Other",
                ],
            },
            "vasp": {
                "default_command": "vasp_std > vasp.out",
                "parallelization": {
                    "ncore": None,
                    "kpar": None,
                },
                "docker": {
                    "enable": False,
                    "image": None,  # commercial license required
                },
            },
            "quantum_espresso": {
                "default_command": "pw.x < pwscf.in > pw-scf.out",
                "pseudo_dir": self.config_directory / "quantum_espresso" / "potentials",
                "docker": {
                    "enable": False,
                    "image": f"docker.io/jacksund/quantum_espresso:v{simmate.__version__}",
                },
            },
            "s3": {
                "bucket": None,
                "access_key": None,
                "secret_key": None,
                "endpoint_url": None,
                "region": None,
                "verify": True,
                "signature_version": None,
            },
            # nightly pg_dump uploaded to the private s3 bucket
            "database_backups": False,
        }

    @cached_property
    def _default_database(self) -> Path:
        # we want to use sqlite3 as our default backend
        db_filename = self.config_directory / "database.sqlite3"
        return {
            "engine": "django.db.backends.sqlite3",
            "name": db_filename,
        }

    @cached_property
    def database_backend(self) -> str:
        if self.database.engine == "django.db.backends.sqlite3":
            return "sqlite3"
        elif self.database.engine == "django.db.backends.postgresql":
            return "postgresql"
        else:
            return "unknown"

    # -------------------------------------------------------------------------

    @cached_property
    def user_settings(self) -> dict:
        """
        A dictionary of keys-values that the user has set via the `setting_source`
        """
        source = self.settings_source

        # no user settings
        if not source:
            return {}
        # a yaml file
        elif isinstance(source, Path):
            with source.open() as file:
                return yaml.full_load(file)
        # environment variables
        elif source == "environment variables":
            return self._get_env_settings()

    @property
    def settings_file(self) -> Path:
        """
        The YAML file that user settings are read from, or will be saved to.
        """
        if isinstance(self.settings_source, Path):
            return self.settings_source
        return self.config_directory / "settings.yaml"

    @cached_property
    def settings_source(self) -> str | Path:
        """
        Where the settings are being loading from.

        There are several options for configuring settings that we check for, in order
        of priority:

        1. environment variables
        2. settings.yaml
        3. nothing (use the default)

        We do NOT allow for a mixture of these. This because tracking down where
        a setting came from would be tricky if there are both environment variables
        and settings files being used.
        """

        # 1. Check if we are running the test suite. If so, we ignore user settings
        # (both env vars and yaml) to ensure identical behavior to the github CI.
        if os.getenv("DJANGO_SETTINGS_MODULE") == "simmate.config.django.settings_test":
            return None

        # 2. check if using environment variables
        prefix = "SIMMATE__"
        env_vars = dict(os.environ)
        if any(var.startswith(prefix) for var in env_vars):
            return "environment variables"

        # 3. settings.yaml file
        settings_file = self.config_directory / "settings.yaml"
        if settings_file.exists():
            return settings_file

        # 3. Using 100% defaults
        return None

    def _get_env_settings(self) -> dict:
        """
        Parses all 'SIMMATE__' settings from available environment variables
        """

        # grab all variables associated with simmate and break down the variables
        # into a "normal" dictionary with proper python types
        # For example:
        #   {"SIMMATE__WEBSITE___REQUIRE_LOGIN": "true"}
        #   ...into..
        #   {"website": {"require_login": True}}
        user_settings = {}
        for key, value in dict(os.environ).items():
            # skip non-simmate settings
            if not key.startswith("SIMMATE__"):
                continue

            # skip simmate settings that are set via a helm chart or docker
            # container, but not updated by user. All of these cloud deployments
            # use "__skip__" as the default value
            if value == "__skip__":
                continue

            # Convert the value to the proper python type.
            value_cleaned = str_to_datatype(
                parameter=key,
                value=value,
                type_mappings=self._input_mappings,
            )

            # split the variable name into basic keys. Note, how we
            # throw out the first key because it is always "simmate".
            # We also convert to lowercase
            components = [c.lower() for c in key.split("__")[1:]]

            # reformat dictionary
            cleaned_setting = {components[-1]: value_cleaned}
            for sub_key in reversed(components[:-1]):
                cleaned_setting = {sub_key: cleaned_setting}

            # add to final set
            user_settings = deep_update(user_settings, cleaned_setting)

        return user_settings

    # -------------------------------------------------------------------------

    @cached_property
    def config_directory(self) -> Path:
        """
        We check for all settings in the user's home directory and in a
        folder named "~/simmate/".

        For windows, this would be something like...
          C:\\Users\\exampleuser\\simmate\\extra_applications

        You can overwrite this with an ENV varaible named `SIMMATE_CONFIG_DIR`
        """
        config_dir = os.getenv("SIMMATE_CONFIG_DIR", None)
        if config_dir:
            return get_directory(config_dir)
        else:
            return get_directory(Path.home() / "simmate")

    @cached_property
    def django_directory(self) -> str:
        """
        Location of the `simmate.website` module & django "base"

        This directory is where simmate.website is located and helps us indicate
        where things like our templates or static files are located. We find this
        by looking at the import path to see where python installed it.
        """
        return Path(website.__file__).absolute().parent

    # -------------------------------------------------------------------------

    def _parse_input(self, input_str) -> str:
        """
        Converts something like
          "bader.docker.enable=True"
        into
          {"bader": {"docker": {"enable": True}}}

        ** Used only in the command line util
        """
        keys, value = input_str.split("=")
        keys = keys.split(".")

        final_dict = {}
        current_level = final_dict
        for key in keys[:-1]:
            current_level = current_level.setdefault(key, {})
        last_key = keys[-1]

        # convert value to the proper data type
        env_name = "SIMMATE__" + input_str.split("=")[0].replace(".", "__").upper()
        value_cleaned = str_to_datatype(
            parameter=env_name,
            value=value,
            type_mappings=self._input_mappings,
        )
        # OPTIMIZE: There might be better ways to do this, such as
        # inspecting the attribute.
        current_level[last_key] = value_cleaned

        return final_dict

    _input_mappings: dict = {
        "SIMMATE__APPS": list[str],
        "SIMMATE__DATABASE__ENGINE": str,
        "SIMMATE__DATABASE__HOST": str,
        "SIMMATE__DATABASE__NAME": str,
        "SIMMATE__DATABASE__USER": str,
        "SIMMATE__DATABASE__PASSWORD": str,
        "SIMMATE__DATABASE__PORT": int,
        "SIMMATE__CLIENT__HOST": str,
        "SIMMATE__CLIENT__API_KEY": str,
        "SIMMATE__DESKTOP__CONTRIBUTE": bool,
        "SIMMATE__WEBSITE__ALLOWED_HOSTS": list[str],
        "SIMMATE__WEBSITE__CSRF_TRUSTED_ORIGINS": list[str],
        "SIMMATE__WEBSITE__DATA": dict,
        "SIMMATE__WEBSITE__DEBUG": bool,
        "SIMMATE__WEBSITE__ENABLE_API_WORKERS": str,
        "SIMMATE__WEBSITE__SECRET_KEY": str,
        "SIMMATE__WEBSITE__STATIC_FILE_HASHES": bool,
        "SIMMATE__WEBSITE__EMAIL__FROM_EMAIL": str,
        "SIMMATE__WEBSITE__EMAIL__HOST": str,
        "SIMMATE__WEBSITE__EMAIL__PORT": int,
        "SIMMATE__WEBSITE__EMAIL__TIMEOUT": int,  # or float...?
        "SIMMATE__WEBSITE__HOME_VIEW": str,
        "SIMMATE__WEBSITE__LOGIN_MESSAGE": str,
        "SIMMATE__WEBSITE__PROFILE_VIEW": str,
        "SIMMATE__WEBSITE__REQUIRE_LOGIN": bool,
        "SIMMATE__WEBSITE__REQUIRE_LOGIN_EXCEPTIONS": list[str],
        "SIMMATE__WEBSITE__REQUIRE_LOGIN_INTERNAL": bool,
        "SIMMATE__WEBSITE__SHOW_FINANCES": bool,
        "SIMMATE__WEBSITE__SOCIAL_OAUTH__MICROSOFT__CLIENT_ID": str,
        "SIMMATE__WEBSITE__SOCIAL_OAUTH__MICROSOFT__SECRET": str,
        "SIMMATE__WEBSITE__SOCIAL_OAUTH__MICROSOFT__TENANT": str,
        "SIMMATE__WEBSITE__SOCIAL_OAUTH__GOOGLE__CLIENT_ID": str,
        "SIMMATE__WEBSITE__SOCIAL_OAUTH__GOOGLE__SECRET": str,
        "SIMMATE__WEBSITE__SOCIAL_OAUTH__GITHUB__CLIENT_ID": str,
        "SIMMATE__WEBSITE__SOCIAL_OAUTH__GITHUB__SECRET": str,
        "SIMMATE__WEBSITE__CHEMDRAW_JS": bool,
        "SIMMATE__WEBSITE__USER_FORMAT": str,
        "SIMMATE__WEBSITE__MAX_FILTER_JOINS": int,
        "SIMMATE__BADER__DOCKER__ENABLE": bool,
        "SIMMATE__QUANTUM_ESPRESSO__DOCKER__ENABLE": bool,
        "SIMMATE__VASP__DOCKER__ENABLE": bool,
        "SIMMATE__MATERIALS_PROJECT__API_KEY": str,
        "SIMMATE__POSTGRES_RDKIT_EXTENSION": bool,
        "SIMMATE__SCRATCH_DIR": str,
        "SIMMATE__CHATBOT__ENDPOINT": str,
        "SIMMATE__CHATBOT__MODEL": str,
        "SIMMATE__CHATBOT__VERSION": str,
        "SIMMATE__CHATBOT__API_KEY": str,
        "SIMMATE__CHATBOT__SQL_URI": str,
        "SIMMATE__CHATBOT__VERBOSE": bool,
        "SIMMATE__CHEMSPACE__MODE": str,
        "SIMMATE__CHEMSPACE__DATASTORE_DIR": str,
        "SIMMATE__CHEMSPACE__S3__URL": str,
        "SIMMATE__CHEMSPACE__S3__ACCESS_KEY": str,
        "SIMMATE__CHEMSPACE__S3__SECRET_KEY": str,
        "SIMMATE__CHEMSPACE__S3__BUCKETS": dict,
        "SIMMATE__CHEMSPACE__FTP__HOST": str,
        "SIMMATE__CHEMSPACE__FTP__USER": str,
        "SIMMATE__CHEMSPACE__FTP__PASSWORD": str,
        "SIMMATE__S3__BUCKET": str,
        "SIMMATE__S3__ACCESS_KEY": str,
        "SIMMATE__S3__SECRET_KEY": str,
        "SIMMATE__S3__ENDPOINT_URL": str,
        "SIMMATE__S3__REGION": str,
        "SIMMATE__S3__VERIFY": bool,
        "SIMMATE__S3__SIGNATURE_VERSION": str,
        "SIMMATE__DATABASE_BACKUPS": bool,
    }


# initialize all settings
settings = SimmateSettings()
