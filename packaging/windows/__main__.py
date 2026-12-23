"""Install only the exact bundled LIVE v2 source, then run the standard local launcher."""
from __future__ import annotations
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

PACKAGE = "Hudoor_LIVE_v2.zip"
# Replaced at build time with the digest of the new package.
EXPECTED = "0000000000000000000000000000000000000000000000000000000000000000"


def prepare():
    if sys.version_info < (3, 11):
        raise RuntimeError("Python 3.11 or newer is required.")
    local = os.environ.get("LOCALAPPDATA")
    if not local or not Path(local).is_absolute():
        raise RuntimeError("Windows LOCALAPPDATA is unavailable.")
    with ZipFile(Path(sys.argv[0]).resolve()) as bundle:
        payload = bundle.read(PACKAGE)
    if hashlib.sha256(payload).hexdigest() != EXPECTED:
        raise RuntimeError("Package is incomplete. Download the launcher again.")
    base = Path(local) / "Hudoor" / "Packages"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = base / ("Hudoor-v2-" + EXPECTED[:12])
    with ZipFile(io.BytesIO(payload)) as release:
        if not target.exists():
            print("Installing bundled Hudoor code in", target, flush=True)
            with tempfile.TemporaryDirectory(dir=base, prefix=".install-") as tmp:
                stage = Path(tmp) / "release"
                release.extractall(stage)
                stage.rename(target)
        for entry in release.infolist():
            # Keep selected-profile.txt and any Python environment across launches.
            item = target / entry.filename
            if (target.is_symlink() or item.is_symlink() or not item.is_file()
                    or not item.resolve().is_relative_to(target.resolve())
                    or item.stat().st_size != entry.file_size or item.read_bytes() != release.read(entry)):
                raise RuntimeError("Application files changed. Nothing overwritten. Check " + str(target))
    return target


def run():
    target = prepare()
    command = [sys.executable, "-I", str(target / "live.py")]
    if len(sys.argv) > 1 and sys.argv[1]:
        command.append(str(Path(sys.argv[1]).resolve()))
    return subprocess.call(command)


if __name__ == "__main__":
    try:
        sys.exit(run())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as exc:
        print("Hudoor LIVE:", exc, file=sys.stderr)
        sys.exit(1)
