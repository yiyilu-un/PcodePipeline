"""Every sub-package exposing `bp` is registered; importing it also registers its models."""
from __future__ import annotations

import importlib
import pkgutil


def register_modules(app) -> None:
    for m in pkgutil.iter_modules(__path__):
        if not m.ispkg:
            continue
        mod = importlib.import_module(f"{__name__}.{m.name}")
        try:
            importlib.import_module(f"{__name__}.{m.name}.models")
        except ModuleNotFoundError:
            pass
        bp = getattr(mod, "bp", None)
        if bp is not None:
            app.register_blueprint(bp)
