"""Licence texts of the installed Python packages. Prints them to standard output."""

from importlib.metadata import distributions

for dist in sorted(distributions(), key=lambda d: d.name.lower()):
    about = dist.metadata
    licence = (
        about.get("License-Expression") or (about.get("License") or "").partition("\n")[0] or "see below"
    )
    print(f"\n{'=' * 80}\n{dist.name} {dist.version} ({licence})\n")
    for file in dist.files or []:
        name = file.name.lower()
        if ".dist-info" in str(file) and name.startswith(("licen", "notice", "copying", "authors")):
            print(file.locate().read_text("utf-8", "replace").strip())
