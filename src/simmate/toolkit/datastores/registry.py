import importlib
from inspect import getmembers, isclass

from simmate.config import settings
from simmate.utils import get_app_submodule

from .base import Datastore


def get_all_datastores() -> list[type[Datastore]]:
    """
    Gives the datastores from all installed apps, sorted by name. These are the
    classes that can be imported from each app's `datastores` module.
    """
    # this app is always installed, so it isn't listed in the settings
    app_names = [*settings.apps, "simmate.apps.configs.InventoryManagementConfig"]

    datastores = {}
    for app_name in app_names:
        module_path = get_app_submodule(app_name, "datastores")
        if not module_path:
            continue
        module = importlib.import_module(module_path)
        for _, datastore in getmembers(module, isclass):
            if issubclass(datastore, Datastore) and datastore.datastore_name:
                datastores[datastore.name_full] = datastore

    return [datastores[name] for name in sorted(datastores)]


def get_datastore(name: str) -> type[Datastore]:
    """
    Gives the datastore with the full name provided (e.g. "pubchem.compounds").
    """
    datastores = {datastore.name_full: datastore for datastore in get_all_datastores()}
    if name not in datastores:
        raise ValueError(f"Unknown datastore: {name}. Use one of {list(datastores)}.")
    return datastores[name]
