from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db import get_db
from app.models import Board, Item, User
from app.schemas import BoardCreate, BoardRead, BoardUpdate

router = APIRouter(prefix="/boards", tags=["boards"])

DB = Annotated[Session, Depends(get_db)]
COVER_SIZE = 4


def get_board_or_404(board_id: int, user: User, db: Session) -> Board:
    # Someone else's board gets the same 404 as a missing one, so ids can't be probed.
    board = db.get(Board, board_id)
    if board is None or board.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Board not found")
    return board


def touch(db: Session, *board_ids: int | None) -> None:
    """Mark boards as just updated (their items changed). Commit is left to the caller."""
    ids = [i for i in board_ids if i is not None]
    if ids:
        db.execute(update(Board).where(Board.id.in_(ids)).values(updated_at=datetime.now(UTC)))


def to_read(db: Session, board: Board, item_count: int) -> BoardRead:
    covers = db.scalars(
        select(Item.id)
        .where(Item.board_id == board.id, Item.has_photo)  # shop photos only, never screenshots
        .order_by(Item.created_at.desc(), Item.id.desc())
        .limit(COVER_SIZE)
    ).all()
    return BoardRead(
        id=board.id, name=board.name, description=board.description, item_count=item_count,
        cover_item_ids=list(covers), created_at=board.created_at, updated_at=board.updated_at,
    )


@router.get("")
def list_boards(user: CurrentUser, db: DB) -> list[BoardRead]:
    """Your boards, most recently updated first."""
    counts = dict(db.execute(
        select(Item.board_id, func.count()).where(Item.user_id == user.id).group_by(Item.board_id)
    ).all())
    boards = db.scalars(select(Board).where(Board.user_id == user.id)
                        .order_by(Board.updated_at.desc(), Board.id.desc()))
    return [to_read(db, b, counts.get(b.id, 0)) for b in boards]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_board(body: BoardCreate, user: CurrentUser, db: DB) -> BoardRead:
    board = Board(user_id=user.id, name=body.name, description=body.description or None)
    db.add(board)
    db.commit()
    db.refresh(board)
    return to_read(db, board, 0)


def _count(db: Session, board: Board) -> int:
    return db.scalar(select(func.count()).select_from(Item).where(Item.board_id == board.id))


@router.get("/{board_id}")
def get_board(board_id: int, user: CurrentUser, db: DB) -> BoardRead:
    board = get_board_or_404(board_id, user, db)
    return to_read(db, board, _count(db, board))


@router.patch("/{board_id}")
def update_board(board_id: int, body: BoardUpdate, user: CurrentUser, db: DB) -> BoardRead:
    board = get_board_or_404(board_id, user, db)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        if changes["name"] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A board needs a name")
        board.name = changes["name"]
    if "description" in changes:
        board.description = changes["description"] or None
    board.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(board)
    return to_read(db, board, _count(db, board))


@router.delete("/{board_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_board(board_id: int, user: CurrentUser, db: DB) -> Response:
    """Delete the board. Its items are kept, just no longer on a board."""
    board = get_board_or_404(board_id, user, db)
    db.execute(update(Item).where(Item.board_id == board.id).values(board_id=None))
    db.delete(board)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
