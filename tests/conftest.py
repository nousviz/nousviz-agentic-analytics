"""Load the plugin as a package without Hermes installed."""
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Hermes's secret scope is not available in tests.
agent = types.ModuleType("agent")
scope = types.ModuleType("agent.secret_scope")
scope.get_secret = lambda name: None
agent.secret_scope = scope
sys.modules.setdefault("agent", agent)
sys.modules.setdefault("agent.secret_scope", scope)

spec = importlib.util.spec_from_file_location(
    "nousviz_plugin", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
module = importlib.util.module_from_spec(spec)
sys.modules["nousviz_plugin"] = module
spec.loader.exec_module(module)
