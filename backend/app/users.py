"""Create users and access tokens. There is no sign-up page: whoever runs the server adds people.

    docker compose exec backend python -m app.users create eileen --claim-unowned
    docker compose exec backend python -m app.users new-token eileen
    docker compose exec backend python -m app.users list

The token is printed once and never stored, only its hash. Lost it? Run new-token: the old
token stops working straight away.
"""

import argparse
import sys

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import hash_token, new_token
from app.db import SessionLocal, create_tables
from app.models import Item, User


class UserError(ValueError):
    pass


def create_user(db: Session, name: str, claim_unowned: bool = False) -> tuple[User, str, int]:
    """Add a user. With claim_unowned, items saved before accounts existed become theirs."""
    name = name.strip()
    if not name or len(name) > 60:
        raise UserError("Name must be 1-60 characters")
    if db.scalar(select(User).where(User.name == name)):
        raise UserError(f"User {name!r} already exists")
    token = new_token()
    user = User(name=name, token_hash=hash_token(token))
    db.add(user)
    db.flush()  # gives user.id
    claimed = 0
    if claim_unowned:
        claimed = db.execute(
            update(Item).where(Item.user_id.is_(None)).values(user_id=user.id)
        ).rowcount
    db.commit()
    return user, token, claimed


def replace_token(db: Session, name: str) -> str:
    user = db.scalar(select(User).where(User.name == name))
    if user is None:
        raise UserError(f"No user called {name!r}")
    token = new_token()
    user.token_hash = hash_token(token)
    db.commit()
    return token


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage Nookmark users and access tokens.")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="add a user and print their token")
    create.add_argument("name")
    create.add_argument("--claim-unowned", action="store_true",
                        help="give this user the items saved before accounts existed")
    commands.add_parser("new-token", help="replace a user's token").add_argument("name")
    commands.add_parser("list", help="show users")
    args = parser.parse_args(argv)

    create_tables()
    with SessionLocal() as db:
        try:
            if args.command == "create":
                user, token, claimed = create_user(db, args.name, args.claim_unowned)
                print(f"Created {user.name}. Claimed {claimed} existing item(s).")
            elif args.command == "new-token":
                token = replace_token(db, args.name)
                print(f"New token for {args.name}. The old one no longer works.")
            else:
                for user in db.scalars(select(User).order_by(User.id)):
                    print(f"{user.id}  {user.name}  created {user.created_at:%Y-%m-%d}")
                return 0
        except UserError as err:
            print(err, file=sys.stderr)
            return 1
    print(f"\n  {token}\n\nCopy it now: it is not stored and won't be shown again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
