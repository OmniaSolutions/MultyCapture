"""One dependency list, written twice, agreeing.

pyproject.toml is what pip installs; requirements.txt is what a developer reads
and what a script that predates the packaging pins against. Nothing compared
them, and they had already diverged: platformdirs and pytesseract were declared
in one and absent from the other, so anyone who followed requirements.txt at
face value got an application that cannot start — multycapture.paths imports
platformdirs at module level.

CI never saw it, because CI installs from pyproject. That is precisely why the
comparison belongs in the suite rather than in a build job.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"
REQUIREMENTS = ROOT / "requirements.txt"

_REQUIREMENT = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)"      # package
    r"(?P<spec>[^;]*)"                            # version specifiers
    r"(?:;(?P<marker>.*))?$"                      # environment marker
)


def _normalize(requirement: str) -> tuple[str, str, str]:
    """(name, specifier, marker) from one requirement, comparably spelled.

    Names are case-insensitive and treat - and _ alike (PEP 503); markers are
    quoted either way by hand. Neither difference is a disagreement.
    """
    m = _REQUIREMENT.match(requirement.strip())
    assert m is not None, f"cannot parse requirement: {requirement!r}"
    name = m.group("name").lower().replace("_", "-")
    spec = re.sub(r"\s+", "", m.group("spec") or "")
    marker = re.sub(r"\s+", " ", (m.group("marker") or "").replace('"', "'")).strip()
    return name, spec, marker


def _from_pyproject() -> dict[str, tuple[str, str]]:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    parsed = [_normalize(r) for r in data["project"]["dependencies"]]
    return {name: (spec, marker) for name, spec, marker in parsed}


def _from_requirements() -> dict[str, tuple[str, str]]:
    found = {}
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()      # trailing comments are prose
        if not line:
            continue
        name, spec, marker = _normalize(line)
        found[name] = (spec, marker)
    return found


def test_both_files_name_the_same_packages():
    declared = set(_from_pyproject())
    listed = set(_from_requirements())

    assert not declared - listed, (
        "pyproject.toml declares dependencies requirements.txt omits: "
        f"{sorted(declared - listed)}"
    )
    assert not listed - declared, (
        "requirements.txt lists dependencies pyproject.toml does not declare: "
        f"{sorted(listed - declared)}"
    )


def test_both_files_ask_for_the_same_versions():
    declared, listed = _from_pyproject(), _from_requirements()
    disagree = {
        name: (declared[name][0], listed[name][0])
        for name in declared.keys() & listed.keys()
        if declared[name][0] != listed[name][0]
    }
    assert not disagree, f"version specifiers differ (pyproject, requirements): {disagree}"


def test_both_files_agree_on_what_is_platform_specific():
    """A dependency Linux-only in one file and unconditional in the other would
    install on Windows from one path and not the other."""
    declared, listed = _from_pyproject(), _from_requirements()
    disagree = {
        name: (declared[name][1], listed[name][1])
        for name in declared.keys() & listed.keys()
        if declared[name][1] != listed[name][1]
    }
    assert not disagree, f"environment markers differ (pyproject, requirements): {disagree}"


def test_the_packages_the_application_imports_at_startup_are_all_declared():
    """The two files agreeing is not enough if both are missing something.

    platformdirs was absent from requirements.txt and imported at module level
    by multycapture.paths, which the CLI, the tray and the recorder all reach.
    """
    declared = set(_from_pyproject())
    for package in ("platformdirs", "pillow", "mss", "pynput", "python-docx"):
        assert package in declared, f"{package} is imported but not declared"
