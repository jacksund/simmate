from django.apps import AppConfig


class AflowConfig(AppConfig):
    name = "simmate.apps.aflow"


class AnalysisDashboardConfig(AppConfig):
    name = "simmate.apps.analysis_dashboard"
    verbose_name = "Analysis Dashboard"
    description_short = (
        "A dashboard for analyzing general datasets with dynamic and interactive plots"
    )
    app_card_template = "analysis_dashboard/app_card.html"


class BaderConfig(AppConfig):
    name = "simmate.apps.bader"


class BaderkitConfig(AppConfig):
    name = "simmate.apps.baderkit"


class BcpcConfig(AppConfig):
    name = "simmate.apps.bcpc"


class BlenderConfig(AppConfig):
    name = "simmate.apps.blender"


class BioviaCosmoConfig(AppConfig):
    name = "simmate.apps.biovia_cosmo"


class CasRegistryConfig(AppConfig):
    name = "simmate.apps.cas_registry"


class ChatbotConfig(AppConfig):
    name = "simmate.apps.chatbot"


class ChemblConfig(AppConfig):
    name = "simmate.apps.chembl"
    load_order = [
        "ChemblDocument",
        "ChemblMolecule",
        "ChemblAssayResult",
    ]


class ChemspaceConfig(AppConfig):
    name = "simmate.apps.chemspace"


class CleaseConfig(AppConfig):
    name = "simmate.apps.clease"


class CodConfig(AppConfig):
    name = "simmate.apps.cod"


class DeepmdConfig(AppConfig):
    name = "simmate.apps.deepmd"


class DevToolsConfig(AppConfig):
    name = "simmate.apps.dev_tools"
    verbose_name = "Dev Tools"
    description_short = (
        "Local diagnostics: git status, Docker containers, and Kubernetes pods"
    )
    # only register urls & show in the website when settings.website.debug is True
    debug_only = True


class EmoleculesConfig(AppConfig):
    name = "simmate.apps.emolecules"


class EnamineConfig(AppConfig):
    name = "simmate.apps.enamine"


class EppoGdConfig(AppConfig):
    name = "simmate.apps.eppo_gd"


class EthereumConfig(AppConfig):
    name = "simmate.apps.ethereum"


class EvolutionConfig(AppConfig):
    name = "simmate.apps.evolution"


class InventoryManagementConfig(AppConfig):
    name = "simmate.apps.inventory_management"
    verbose_name = "Inventory Management"
    description_short = "A dashboard for tracking lab chemicals, containers, batches, and storage locations"
    app_card_template = "inventory_management/app_card.html"


class JarvisConfig(AppConfig):
    name = "simmate.apps.jarvis"


class LabAutomationConfig(AppConfig):
    name = "simmate.apps.lab_automation"
    verbose_name = "Lab Automation"
    description_short = "A dashboard for controling and monitoring sensors/devices"
    app_card_template = "lab_automation/app_card.html"


class MaterialsProjectConfig(AppConfig):
    name = "simmate.apps.materials_project"


class OpeneyeOmegaConfig(AppConfig):
    name = "simmate.apps.openeye_omega"


class OqmdConfig(AppConfig):
    name = "simmate.apps.oqmd"


class PdbConfig(AppConfig):
    name = "simmate.apps.pdb"


class PpdbConfig(AppConfig):
    name = "simmate.apps.ppdb"


class PriceCatalogConfig(AppConfig):
    name = "simmate.apps.price_catalog"


class ProjectManagementConfig(AppConfig):
    name = "simmate.apps.project_management"
    verbose_name = "Project Management"
    description_short = "A dashboard for tracking project status, teams, and funding"
    app_card_template = "project_management/app_card.html"

    def ready(self):
        # signals a wallet creation for new users
        import simmate.apps.project_management.signals  # noqa: F401


class PubchemConfig(AppConfig):
    name = "simmate.apps.pubchem"


class PuzzlesAndGamesConfig(AppConfig):
    name = "simmate.apps.puzzles_and_games"
    verbose_name = "Puzzles and Games"
    description_short = "Daily science games, such as a mini crossword and trivia"
    app_card_template = "puzzles_and_games/app_card.html"


class QuantumEspressoConfig(AppConfig):
    name = "simmate.apps.quantum_espresso"


class RdkitConfig(AppConfig):
    name = "simmate.apps.rdkit"


class SchrodingerConfig(AppConfig):
    name = "simmate.apps.schrodinger"


class SurflexConfig(AppConfig):
    name = "simmate.apps.surflex"


class VaspConfig(AppConfig):
    name = "simmate.apps.vasp"


class WarrenLabConfig(AppConfig):
    name = "simmate.apps.warren_lab"
