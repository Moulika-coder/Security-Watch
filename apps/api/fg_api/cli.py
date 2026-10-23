"""Admin utilities. Usage: python -m fg_api.cli create-admin --email you@example.com"""

import argparse
import getpass
import sys

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select
from sqlalchemy.orm import Session

from fg_api.db import get_engine
from fg_api.models import Role, User
from fg_api.security import hash_password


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


def main() -> int:
    parser = argparse.ArgumentParser(prog="fg_api.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-admin", help="Create an administrator account")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", default="Administrator")
    args = parser.parse_args()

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
