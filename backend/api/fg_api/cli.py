"""Admin utilities. Usage: python -m fg_api.cli create-admin --email you@example.com"""

import argparse
import getpass
import secrets
import sys

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select
from sqlalchemy.orm import Session

from fg_api.core.db import get_engine
from fg_api.core.security import encrypt_secret, hash_password
from fg_api.models import Camera, Role, User


def create_admin(email: str, full_name: str, password: str) -> None:
    email = validate_email(email, check_deliverability=False).normalized.lower()
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters")
    with Session(get_engine()) as db:
        if db.scalar(select(User.id).where(User.email == email)):
            raise ValueError(f"User {email} already exists")
        db.add(
            User(
                email=email,
                full_name=full_name,
                password_hash=hash_password(password),
                role=Role.admin,
            )
        )
        db.commit()


DEMO_EMAIL = "demo@fallguard.local"
DEMO_CAMERA = "Laptop"


def demo_setup() -> None:
    """Prepare a first run: an admin (only if no users exist) and a webcam camera. Prints
    `KEY=value` lines for the demo script to read."""
    with Session(get_engine()) as db:
        if db.scalar(select(User.id).limit(1)) is None:
            password = secrets.token_urlsafe(12)
            db.add(
                User(
                    email=DEMO_EMAIL,
                    full_name="Demo Admin",
                    password_hash=hash_password(password),
                    role=Role.admin,
                )
            )
            print(f"LOGIN_EMAIL={DEMO_EMAIL}")
            print(f"LOGIN_PASSWORD={password}")
        camera = db.scalar(select(Camera).order_by(Camera.id).limit(1))
        if camera is None:
            camera = Camera(name=DEMO_CAMERA, source_encrypted=encrypt_secret("0"))
            db.add(camera)
        db.commit()
        print(f"CAMERA_ID={camera.id}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="fg_api.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-admin", help="Create an administrator account")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", default="Administrator")
    sub.add_parser("demo-setup", help="Create a demo admin and webcam camera if missing")
    args = parser.parse_args()

    if args.command == "demo-setup":
        demo_setup()
        return 0

    password = getpass.getpass("Password (min 10 chars): ")
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match", file=sys.stderr)
        return 1
    try:
        create_admin(args.email, args.name, password)
    except (ValueError, EmailNotValidError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Admin {args.email} created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
