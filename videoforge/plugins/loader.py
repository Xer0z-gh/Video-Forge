"""Plugin discovery and loading with per-plugin failure isolation.

A plugin is a module exposing:
  - VIDEOFORGE_PLUGIN = {"name": str, "version": str, "api": int}
  - def register(reg: ExtensionRegistry) -> None

Discovery sources (all optional, all additive):
  1. Explicit modules passed to load_plugins() (tests, embedding)
  2. The VIDEOFORGE_PLUGINS env var: comma-separated importable module names
  3. Installed entry points in group 'videoforge.plugins'

One bad plugin never breaks the app: import/register errors are captured
and reported, and loading continues."""

from __future__ import annotations

import importlib
import os
from importlib import metadata

from .registry import REGISTRY, ExtensionRegistry

API_VERSION = 1


def _load_one(reg: ExtensionRegistry, module, errors: list[str],
              origin: str) -> None:
    name = getattr(module, "__name__", str(module))
    meta = getattr(module, "VIDEOFORGE_PLUGIN", None)
    if not isinstance(meta, dict) or "name" not in meta:
        errors.append(f"{name}: missing VIDEOFORGE_PLUGIN metadata dict")
        return
    api = meta.get("api")
    if api != API_VERSION:
        errors.append(f"{meta['name']}: API version {api!r} != {API_VERSION} "
                      "(plugin skipped)")
        return
    hook = getattr(module, "register", None)
    if not callable(hook):
        errors.append(f"{meta['name']}: no register(reg) function")
        return
    if any(p["name"] == meta["name"] for p in reg.plugins):
        return  # idempotent: already loaded
    reg._begin(meta["name"])
    try:
        hook(reg)
    except Exception as e:  # a plugin's registration must never crash the host
        reg._current = None
        errors.append(f"{meta['name']}: register() failed: {e}")
        return
    reg._end({**meta, "origin": origin})


def _import(module_name: str, errors: list[str]):
    try:
        return importlib.import_module(module_name)
    except Exception as e:
        errors.append(f"{module_name}: import failed: {e}")
        return None


def load_plugins(reg: ExtensionRegistry | None = None, modules=None,
                 use_env: bool = True, use_entry_points: bool = True
                 ) -> tuple[ExtensionRegistry, list[str]]:
    """Discover and register plugins. Returns (registry, errors). Never
    raises for plugin-level problems — those land in `errors`."""
    reg = reg or REGISTRY
    errors: list[str] = []

    for mod in modules or []:
        m = _import(mod, errors) if isinstance(mod, str) else mod
        if m is not None:
            _load_one(reg, m, errors, origin="explicit")

    if use_env:
        for mod_name in filter(None, (n.strip() for n in
                                      os.environ.get("VIDEOFORGE_PLUGINS", "").split(","))):
            m = _import(mod_name, errors)
            if m is not None:
                _load_one(reg, m, errors, origin="env")

    if use_entry_points:
        try:
            eps = metadata.entry_points(group="videoforge.plugins")
        except Exception:
            eps = []
        for ep in eps:
            try:
                m = ep.load()
            except Exception as e:
                errors.append(f"{ep.name}: entry point load failed: {e}")
                continue
            _load_one(reg, m, errors, origin="entry_point")

    return reg, errors
