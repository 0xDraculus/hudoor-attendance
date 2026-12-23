"""Generate new installation secrets without overwriting existing installations."""
import argparse
import base64
import hashlib
import os
from pathlib import Path
import secrets

def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 650000).hex()

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group(required=True)
    modes.add_argument("--live", action="store_true")
    modes.add_argument("--mock", action="store_true")
    modes.add_argument("--reset-password", action="store_true")
    cli.add_argument("--out", default=".env")
    args = cli.parse_args()
    password = secrets.token_urlsafe(18)
    salt = secrets.token_hex(16)
    value = salt + "." + password_hash(password, salt)
    if args.reset_password:
        print("Replace only ADMIN_HASH in your existing .env and restart.")
        print("ADMIN_HASH=" + value)
    else:
        path = Path(args.out)
        overrides = {
            "MOCK_MODE": str(args.mock).lower(),
            "USE_CDN": str(args.mock).lower(),
            "SECRET_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
            "ADMIN_HASH": value,
        }
        lines = Path(__file__).with_name(".env.example").read_text("utf-8").splitlines()
        content = []
        for line in lines:
            key = line.partition("=")[0]
            content.append(f"{key}={overrides[key]}" if key in overrides else line)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write("\n".join(content) + "\n")
        print("Created", path)
    print("admin /", password)

if __name__ == "__main__":
    main()
