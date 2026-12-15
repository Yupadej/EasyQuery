"""Upload files and query them as tables."""

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, Response, UploadFile, status
from starlette.concurrency import run_in_threadpool

from app.api.deps import SettingsDep, UploadsDep, UserDep
from app.models.onboarding import UploadedTable
from app.services.uploads import ALLOWED_EXTENSIONS, UploadError, UploadTooLargeError

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

CHUNK_BYTES = 1024 * 1024


@router.post("", response_model=UploadedTable, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: Annotated[UploadFile, File(description=f"One of: {', '.join(ALLOWED_EXTENSIONS)}")],
    settings: SettingsDep,
    uploads: UploadsDep,
    user: UserDep,
    table_name: Annotated[
        str | None, Form(description="Table name; defaults to the file name.")
    ] = None,
    replace: Annotated[bool, Form(description="Overwrite a table with the same name.")] = False,
) -> UploadedTable:
    """Load a file so you can ask questions about it with ``"connection": "uploads"``.

    CSV, TSV, Excel (.xlsx, first sheet), Parquet and JSON become tables in your uploads
    database. SQLite and DuckDB files are added as connections of their own.
    """
    original = Path(file.filename or "upload").name
    if Path(original).suffix.lower() not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(ALLOWED_EXTENSIONS)
        raise UploadError(f"Unsupported file type '{Path(original).suffix}'. Allowed: {allowed}.")
    limit = settings.upload_max_mb * 1024 * 1024
    temp = uploads.temp_dir(user) / f"{uuid.uuid4().hex}{Path(original).suffix.lower()}"
    written = 0
    try:
        with temp.open("wb") as handle:
            while chunk := await file.read(CHUNK_BYTES):
                written += len(chunk)
                if written > limit:
                    msg = f"File is larger than UPLOAD_MAX_MB ({settings.upload_max_mb} MB)."
                    raise UploadTooLargeError(msg)
                handle.write(chunk)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return await run_in_threadpool(
        uploads.ingest, user, temp, original, table_name=table_name, replace=replace
    )


@router.get("", response_model=list[UploadedTable])
async def list_uploads(uploads: UploadsDep, user: UserDep) -> list[UploadedTable]:
    """List the tables in your uploads database."""
    return await run_in_threadpool(uploads.list_tables, user)


@router.delete("/{table}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_upload(table: str, uploads: UploadsDep, user: UserDep) -> Response:
    """Delete an uploaded table."""
    await run_in_threadpool(uploads.delete_table, user, table)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
