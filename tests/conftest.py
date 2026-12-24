import importlib.util
from pathlib import Path

ROOT = Path(__file__).parent.parent


def load_script(skill: str, name: str):
    path = ROOT / "skills" / skill / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
