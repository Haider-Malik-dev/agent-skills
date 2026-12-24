"""Every skill follows the Agent Skills format and mentions only files that exist."""

import json
import re
import sys

import pytest
import yaml
from conftest import ROOT

SKILLS = sorted((ROOT / "skills").iterdir())


def parse(folder):
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    _, front, body = text.split("---\n", 2)
    return yaml.safe_load(front), body


@pytest.mark.parametrize("folder", SKILLS, ids=lambda p: p.name)
def test_frontmatter(folder):
    front, body = parse(folder)
    assert front["name"] == folder.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", front["name"]) and len(front["name"]) <= 64
    assert 0 < len(front["description"]) <= 1024
    assert "<" not in front["description"]
    assert len(body.splitlines()) < 500


@pytest.mark.parametrize("folder", SKILLS, ids=lambda p: p.name)
def test_mentioned_files_exist(folder):
    _, body = parse(folder)
    mentioned = set(re.findall(r"\b((?:scripts|references)/[\w.-]+\w)", body))
    bundled = {p.relative_to(folder).as_posix() for p in folder.glob("*/*.*")}
    assert mentioned == bundled


@pytest.mark.parametrize("script", sorted(ROOT.glob("skills/*/scripts/*.py")), ids=lambda p: p.name)
def test_scripts_need_only_the_standard_library(script):
    imports = re.findall(r"^(?:from|import) (\w+)", script.read_text(encoding="utf-8"), re.M)
    assert set(imports) <= sys.stdlib_module_names


def test_plugin_and_marketplace_agree():
    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
    (entry,) = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())["plugins"]
    assert (entry["name"], entry["description"]) == (plugin["name"], plugin["description"])
