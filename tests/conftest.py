"""Shared helpers for loading integration modules without Home Assistant.

The integration package ``custom_components/xiaomi_scale_4pro`` is normally
imported by Home Assistant.  Its modules only use plain Python plus
``cryptography``/``aiohttp``, so the tests load them straight from source and
stub out the package objects to avoid executing ``__init__.py`` (which imports
Home Assistant).
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

PKG_DIR = (
    pathlib.Path(__file__).resolve().parents[1]
    / "custom_components"
    / "xiaomi_scale_4pro"
)


def _ensure_package(name: str, path: pathlib.Path) -> None:
    if name in sys.modules:
        return
    package = types.ModuleType(name)
    package.__path__ = [str(path)]  # type: ignore[attr-defined]
    sys.modules[name] = package


def load_module(name: str):
    """Load ``xiaomi_scale_4pro.<name>`` from source (``gatt.session`` style)."""
    _ensure_package("xiaomi_scale_4pro", PKG_DIR)
    if name.startswith("gatt."):
        _ensure_package("xiaomi_scale_4pro.gatt", PKG_DIR / "gatt")

    full_name = f"xiaomi_scale_4pro.{name}"
    if full_name in sys.modules:
        return sys.modules[full_name]

    spec = importlib.util.spec_from_file_location(
        full_name, PKG_DIR / f"{name.replace('.', '/')}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module
