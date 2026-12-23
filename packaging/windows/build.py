"""Package the application manifest into a standalone Windows launcher."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ARCHIVE = "Hudoor_LIVE_v2.zip"


def release_zip():
    files = ["START_LIVE.cmd", "READ_ME_AR.txt", "live.py"]
    listing = (ROOT / "hudoor/PROJECT_TREE.txt").read_text(encoding="utf-8")
    for item in listing.splitlines():
        path = Path(item)
        if (not item or path.is_absolute() or path.drive or ".." in path.parts
                or any(part in {"data", "backups", ".venv", "__pycache__"} for part in path.parts)
                or (path.name.startswith(".env") and path.name != ".env.example")
                or path.suffix.lower() in {".key", ".pem", ".db", ".csv", ".xlsx", ".log"}
                or ".sqlite" in path.name.lower()):
            raise ValueError(f"Unsafe package entry {item!r}")
        files.append("hudoor/" + path.as_posix())
    buf = BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED, compresslevel=9) as release:
        for name in files:
            source = ROOT / name
            if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
                raise ValueError(f"Unexpected source path {name!r}")
            release.write(source, name)
    return buf.getvalue()


def main():
    payload = release_zip()
    digest = sha256(payload).hexdigest()
    main_source = (HERE / "__main__.py").read_text(encoding="utf-8")
    main_source, count = re.subn(r'^EXPECTED = "[0-9a-f]{64}"$', f'EXPECTED = "{digest}"',
                                 main_source, flags=re.M)
    if count != 1:
        raise ValueError("Could not set the embedded package checksum")
    prefix = (HERE / "start.cmd").read_text(encoding="ascii").replace("\n", "\r\n")
    dest = ROOT / "dist" / "RUN_HUDOOR_LIVE.cmd"
    dest.parent.mkdir(exist_ok=True)
    with dest.open("wb") as stream:
        stream.write(prefix.encode("ascii"))
        with ZipFile(stream, "w") as bundle:
            bundle.writestr("__main__.py", main_source)
            bundle.writestr(ARCHIVE, payload)
    with ZipFile(dest) as bundle:
        if bundle.testzip() or bundle.read(ARCHIVE) != payload:
            raise ValueError("Launcher verification failed")
    print(dest)


if __name__ == "__main__":
    main()
