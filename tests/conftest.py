import importlib.util
import os
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
WORK = PROJECT / ".work"
WORK.mkdir(exist_ok=True)
os.environ.setdefault("ASTRBOT_ROOT", str(WORK / "astrbot-tests"))

spec = importlib.util.spec_from_file_location(
    "astrwishs", PROJECT / "__init__.py", submodule_search_locations=[str(PROJECT)]
)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
