"""HTTP routes for registered databases."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from querylens.auth.dependencies import AuthContext
from querylens.databases.store import (
    DatabaseConflict,
    DatabaseNotFound,
    create,
    delete_for_user,
    list_for_user,
)


class DatabaseCreate(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$", max_length=64)
    display_name: str = Field(min_length=1, max_length=120)
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=5432, ge=1, le=65535)
    dbname: str = Field(min_length=1, max_length=63)
    username: str = Field(min_length=1, max_length=63)
    password: str = Field(min_length=1, max_length=256)
    sslmode: str = Field(default="prefer", max_length=32)


class DatabaseOut(BaseModel):
    id: str
    display_name: str
    host: str
    port: int
    dbname: str
    username: str
    sslmode: str
    builtin: bool = False


def build_database_router(
    *,
    connect: Callable[[], Any],
    current_user: Callable[[Request], AuthContext],
    encryption_key: str,
    builtin: dict[str, str],
) -> APIRouter:
    router = APIRouter(prefix="/databases", tags=["databases"])

    @router.get("", response_model=list[DatabaseOut])
    def list_databases(request: Request) -> list[DatabaseOut]:
        auth = current_user(request)
        out: list[DatabaseOut] = [
            DatabaseOut(
                id=db_id,
                display_name=db_id.replace("_", " ").title(),
                host="(configured)",
                port=0,
                dbname=db_id,
                username="(readonly)",
                sslmode="prefer",
                builtin=True,
            )
            for db_id in sorted(builtin)
        ]
        with connect() as conn:
            for row in list_for_user(conn, auth.user_id):
                out.append(
                    DatabaseOut(
                        id=row.id,
                        display_name=row.display_name,
                        host=row.host,
                        port=row.port,
                        dbname=row.dbname,
                        username=row.username,
                        sslmode=row.sslmode,
                        builtin=False,
                    )
                )
        return out

    @router.post("", response_model=DatabaseOut, status_code=status.HTTP_201_CREATED)
    def register_database(body: DatabaseCreate, request: Request) -> DatabaseOut:
        auth = current_user(request)
        if body.id in builtin:
            raise HTTPException(status_code=409, detail="id is reserved for a built-in database")
        if not encryption_key:
            raise HTTPException(status_code=500, detail="encryption key is not configured")
        with connect() as conn:
            try:
                row = create(
                    conn,
                    user_id=auth.user_id,
                    database_id=body.id,
                    display_name=body.display_name,
                    host=body.host,
                    port=body.port,
                    dbname=body.dbname,
                    username=body.username,
                    password=body.password,
                    sslmode=body.sslmode,
                    encryption_key=encryption_key,
                )
                conn.commit()
            except DatabaseConflict as exc:
                raise HTTPException(status_code=409, detail="database id already exists") from exc
        return DatabaseOut(
            id=row.id,
            display_name=row.display_name,
            host=row.host,
            port=row.port,
            dbname=row.dbname,
            username=row.username,
            sslmode=row.sslmode,
            builtin=False,
        )

    @router.delete("/{database_id}", status_code=status.HTTP_204_NO_CONTENT)
    def remove_database(database_id: str, request: Request) -> None:
        auth = current_user(request)
        if database_id in builtin:
            raise HTTPException(status_code=400, detail="cannot delete a built-in database")
        with connect() as conn:
            try:
                delete_for_user(conn, auth.user_id, database_id)
                conn.commit()
            except DatabaseNotFound as exc:
                raise HTTPException(status_code=404, detail="database not found") from exc

    return router
