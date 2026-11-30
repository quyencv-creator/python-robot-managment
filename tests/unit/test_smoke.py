import importlib

import fleet

PACKAGES = ["domain", "messaging", "sim", "fleet_state", "scheduler", "api", "storage", "observability"]


def test_version() -> None:
    assert fleet.__version__ == "0.1.0"


def test_subpackages_import() -> None:
    for name in PACKAGES:
        importlib.import_module(f"fleet.{name}")
