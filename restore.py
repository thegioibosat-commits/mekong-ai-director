"""Extract Director backup entries to a private staging directory."""
import re
import sys
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZipFile

archive, destination = sys.argv[1:]
with ZipFile(archive) as backup:
    entries = backup.infolist()
    if len(entries) > 10000 or sum(entry.file_size for entry in entries) > 1024**3:
        raise ValueError("Backup exceeds extraction limits")
    seen = set()
    for entry in entries:
        name = entry.filename.rstrip("/")
        parts = name.split("/")
        allowed = (
            name == "state.json" and not entry.is_dir()
            or parts[0] == "files" and len(parts) == 3 and not entry.is_dir()
            or parts[0] == "exports" and len(parts) == 2 and not entry.is_dir()
            or entry.is_dir() and (
                name == "exports" or parts[0] == "files" and len(parts) <= 2
            )
        )
        if not allowed or name in seen or any(
            part in {".", ".."} or not re.fullmatch(r"[a-zA-Z0-9_.-]+", part)
            for part in parts
        ):
            raise ValueError("Invalid backup entry")
        seen.add(name)
        if entry.is_dir():
            continue
        target = Path(destination, *parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        with backup.open(entry) as src, target.open("xb") as dst:
            copyfileobj(src, dst)
