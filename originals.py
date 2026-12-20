"""Check that the program files are the originals.

The licence does not allow changes. files.sha256 lists every program file. The
data folder with the owner's settings and history is not part of the check.
"""

import hashlib

import settings

LIST = settings.FOLDER / "files.sha256"
CHECKED = ("*.py", "*.sql", "*.json", "*.html", "LICENSE", "static/**/*")


def program_files():
    """Every file that belongs to the program, as paths from its folder."""
    found = set()
    for pattern in CHECKED:
        found.update(p.relative_to(settings.FOLDER).as_posix()
                     for p in settings.FOLDER.glob(pattern) if p.is_file())
    return found


def changed_files():
    """Names of files that were changed, added or removed."""
    try:
        lines = LIST.read_text(encoding="utf-8").splitlines()
        expected = {name: digest for digest, name in (line.split("  ", 1) for line in lines if line)}
    except (OSError, ValueError):
        return [LIST.name]

    present = program_files()
    changed = set(expected) ^ present
    for name in set(expected) & present:
        if hashlib.sha256((settings.FOLDER / name).read_bytes()).hexdigest() != expected[name]:
            changed.add(name)
    return sorted(changed)
