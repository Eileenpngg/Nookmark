"""Account tasks for whoever runs the server. People sign up in the web app.

    docker compose exec backend python -m app.users list
    docker compose exec backend python -m app.users claim-unowned you@example.com
    docker compose exec backend python -m app.users reset-password you@example.com
    docker compose exec backend python -m app.users script-token you@example.com
    docker compose exec -it backend python -m app.users delete-unowned

claim-unowned: items saved before accounts existed become yours.
reset-password: asks for a new password (not echoed) and signs out every session.
script-token: prints a 30-day token for scripts such as accuracy.collect. Shown once.
delete-unowned: deletes the items saved before accounts existed, after asking. (The accuracy
test set keeps its own copies of screenshots in accuracy/images.)
"""

import argparse
import getpass
import sys

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.auth import AuthError, check_password_rules, hash_password, normalise_email, start_session
from app.db import SessionLocal, create_tables
from app.models import AuthSession, Item, User


def find_user(db: Session, email: str) -> User:
    user = db.scalar(select(User).where(User.email == normalise_email(email)))
    if user is None:
        raise AuthError(f"No account for {email}. Sign up in the web app first.")
    return user


def claim_unowned(db: Session, email: str) -> int:
    user = find_user(db, email)
    claimed = db.execute(update(Item).where(Item.user_id.is_(None)).values(user_id=user.id)).rowcount
    db.commit()
    return claimed


def delete_unowned(db: Session) -> int:
    deleted = db.execute(delete(Item).where(Item.user_id.is_(None))).rowcount
    db.commit()
    return deleted


def reset_password(db: Session, email: str, password: str) -> None:
    user = find_user(db, email)
    check_password_rules(password)
    user.password_hash = hash_password(password)
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))  # sign out everywhere
    db.commit()


def main(argv: list[str] | None = None, ask=getpass.getpass, confirm=input) -> int:
    parser = argparse.ArgumentParser(description="Nookmark account tasks.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show accounts")
    commands.add_parser("delete-unowned", help="delete the items saved before accounts existed")
    for name, text in [("claim-unowned", "take the items saved before accounts existed"),
                       ("reset-password", "set a new password and sign out everywhere"),
                       ("script-token", "print a 30-day token for scripts")]:
        commands.add_parser(name, help=text).add_argument("email")
    args = parser.parse_args(argv)

    create_tables()
    with SessionLocal() as db:
        try:
            if args.command == "list":
                for user in db.scalars(select(User).order_by(User.id)):
                    print(f"{user.id}  {user.email}  joined {user.created_at:%Y-%m-%d}")
            elif args.command == "delete-unowned":
                count = db.scalar(select(func.count()).select_from(Item).where(Item.user_id.is_(None)))
                if not count:
                    print("No unowned items.")
                elif confirm(f"Delete {count} unowned item(s)? This can't be undone. [y/N] ").strip().lower() == "y":
                    print(f"Deleted {delete_unowned(db)} item(s).")
                else:
                    print("Nothing deleted.")
            elif args.command == "claim-unowned":
                print(f"{claim_unowned(db, args.email)} item(s) now belong to {args.email}.")
            elif args.command == "reset-password":
                password = ask("New password: ")
                if password != ask("Again: "):
                    raise AuthError("The two passwords don't match")
                reset_password(db, args.email, password)
                print("Password changed. All sessions were signed out.")
            else:
                token = start_session(db, find_user(db, args.email), "script")
                print(f"\n  {token}\n\nValid for 30 days. Shown once: copy it now.")
        except AuthError as err:
            print(err, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
