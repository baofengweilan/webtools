"""webtools.skill - install the bundled agent skill.

The skill text ships inside the package (``webtools/skills/webtools/SKILL.md``),
so it is available from a wheel/PyPI install too, not just a source checkout.

    webtools skill install          # copy into user skill dirs
    webtools skill install --dir X  # copy into an explicit dir
    webtools skill path             # print the packaged skill path
"""
import shutil
from importlib import resources
from pathlib import Path

SKILL_NAME = "webtools"


def source_path() -> Path:
    """Path to the bundled SKILL.md (works from wheel and editable installs)."""
    ref = resources.files("webtools.skills").joinpath("webtools", "SKILL.md")
    with resources.as_file(ref) as path:
        if path.exists():
            return Path(path)
    # last-resort source-tree fallback
    return Path(__file__).resolve().parent / "skills" / "webtools" / "SKILL.md"


def targets() -> list:
    """Default user skill dirs. ~/.agents is used by ZCode and similar;
    ~/.claude is added only when Claude Code is present."""
    home = Path.home()
    out = [home / ".agents" / "skills" / SKILL_NAME]
    if (home / ".claude").exists():
        out.append(home / ".claude" / "skills" / SKILL_NAME)
    return out


def install(dest=None) -> list:
    """Copy SKILL.md into dest (or all default targets). Returns written paths."""
    src = source_path()
    if not src.exists():
        raise FileNotFoundError(f"bundled skill missing: {src}")
    dirs = [Path(dest)] if dest else targets()
    written = []
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
        dst = d / "SKILL.md"
        shutil.copyfile(src, dst)
        written.append(str(dst))
    return written


def uninstall(dest=None) -> list:
    """Remove SKILL.md from dest (or all default targets)."""
    dirs = [Path(dest)] if dest else targets()
    removed = []
    for d in dirs:
        path = d / "SKILL.md"
        if path.exists():
            path.unlink()
            removed.append(str(path))
        try:
            d.rmdir()
        except OSError:
            pass
    return removed
