"""File uploads into the per-user DuckDB database, via the service and the API."""

import io
import json
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import duckdb
import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_llm
from app.core.config import Settings
from app.services.container import Services, build_services
from app.services.uploads import UploadConflictError, UploadError, table_name_from
from tests.conftest import ScriptedLLM

USER = "local"


@pytest.fixture
def services(settings: Settings) -> Iterator[Services]:
    built = build_services(settings)
    yield built
    built.close()


def _file(tmp_path: Path, name: str, content: bytes) -> Path:
    path = tmp_path / f"incoming-{name}"
    path.write_bytes(content)
    return path


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("Sales 2025.csv", "sales_2025"),
        ("2025-report.xlsx", "t_2025_report"),
        ("order.parquet", "order_data"),
        ("ÜBER données.csv", "ber_donn_es"),
        ("....csv", "uploaded"),
    ],
)
def test_table_names(filename: str, expected: str) -> None:
    assert table_name_from(filename) == expected


def test_csv_with_messy_headers(services: Services, tmp_path: Path) -> None:
    path = _file(tmp_path, "a.csv", b"Order ID,Amount (USD)\n1,10.5\n2,20\n")
    table = services.uploads.ingest(USER, path, "Orders Q1.csv")
    assert table.table == "orders_q1"
    assert [c.name for c in table.columns] == ["order_id", "amount_usd"]
    assert table.rows == 2
    assert not path.exists()  # the temporary file is consumed


def test_latin1_csv_falls_back(services: Services, tmp_path: Path) -> None:
    content = "city,region\nZürich,Süd\nMálaga,Sur\n".encode("latin-1")
    table = services.uploads.ingest(USER, _file(tmp_path, "b.csv", content), "cities.csv")
    assert table.rows == 2
    engine = services.registry.engine("uploads")
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT city FROM cities ORDER BY 1").fetchall() == [
            ("Málaga",),
            ("Zürich",),
        ]


def test_excel_parquet_json_and_tsv(services: Services, tmp_path: Path) -> None:
    workbook = openpyxl.Workbook()
    workbook.active.append(["Product", "Units Sold"])  # type: ignore[union-attr]
    workbook.active.append(["Hat", 3])  # type: ignore[union-attr]
    buffer = io.BytesIO()
    workbook.save(buffer)
    xlsx = services.uploads.ingest(USER, _file(tmp_path, "c.xlsx", buffer.getvalue()), "stock.xlsx")
    assert [c.name for c in xlsx.columns] == ["product", "units_sold"]

    parquet = tmp_path / "p.parquet"
    con = duckdb.connect()
    con.execute(f"COPY (SELECT 1 AS id, 'a' AS tag) TO '{parquet.as_posix()}' (FORMAT parquet)")
    con.close()
    assert services.uploads.ingest(USER, parquet, "tags.parquet").rows == 1

    events = json.dumps([{"kind": "click"}, {"kind": "view"}]).encode()
    assert services.uploads.ingest(USER, _file(tmp_path, "e.json", events), "events.json").rows == 2

    tsv = b"a\tb\n1\t2\n"
    assert [
        c.name
        for c in services.uploads.ingest(USER, _file(tmp_path, "t.tsv", tsv), "t.tsv").columns
    ] == ["a", "b"]

    tables = {t.table: t for t in services.uploads.list_tables(USER)}
    assert set(tables) == {"stock", "tags", "events", "t"}
    assert tables["stock"].source_file == "stock.xlsx"


def test_conflict_replace_and_delete(services: Services, tmp_path: Path) -> None:
    services.uploads.ingest(USER, _file(tmp_path, "1.csv", b"x\n1\n"), "data.csv")
    with pytest.raises(UploadConflictError):
        services.uploads.ingest(USER, _file(tmp_path, "2.csv", b"x\n1\n2\n"), "data.csv")
    replaced = services.uploads.ingest(
        USER, _file(tmp_path, "3.csv", b"x\n1\n2\n"), "data.csv", replace=True
    )
    assert (replaced.replaced, replaced.rows) == (True, 2)
    services.uploads.delete_table(USER, "data")
    assert services.uploads.list_tables(USER) == []


def test_unsupported_and_unreadable_files(services: Services, tmp_path: Path) -> None:
    with pytest.raises(UploadError, match="Unsupported"):
        services.uploads.ingest(USER, _file(tmp_path, "x.exe", b"MZ"), "tool.exe")
    with pytest.raises(UploadError, match="Could not"):
        services.uploads.ingest(USER, _file(tmp_path, "bad.parquet", b"not parquet"), "bad.parquet")


def test_uploads_connection_is_read_only(services: Services, tmp_path: Path) -> None:
    services.uploads.ingest(USER, _file(tmp_path, "r.csv", b"x\n1\n"), "r.csv")
    with (
        services.registry.engine("uploads").connect() as conn,
        pytest.raises(Exception, match="read-only"),
    ):
        conn.exec_driver_sql("DELETE FROM r")


def test_database_file_becomes_its_own_connection(services: Services, tmp_path: Path) -> None:
    db = tmp_path / "books.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE books (title TEXT)")
    con.commit()
    con.close()
    result = services.uploads.ingest(USER, db, "My Books.sqlite")
    assert result.table == "my_books"
    entry = services.registry.entry_for("my_books", USER)
    assert entry.source == "saved"


# ---------------------------------------------------------------------------- API


@pytest.fixture
def api(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


def test_upload_and_ask_through_the_api(api: TestClient) -> None:
    created = api.post(
        "/api/uploads",
        files={"file": ("Sales.csv", b"region,amount\nNord,10\nSud,5\nNord,2\n", "text/csv")},
    )
    assert created.status_code == 201, created.text
    assert created.json()["table"] == "sales"

    llm = ScriptedLLM("SELECT region, SUM(amount) AS total FROM sales GROUP BY 1 ORDER BY 1")
    api.app.dependency_overrides[get_llm] = lambda: llm  # type: ignore[attr-defined]
    answer = api.post("/api/query", json={"question": "total by region", "connection": "uploads"})
    assert answer.json()["status"] == "ok"
    assert answer.json()["rows"] == [["Nord", 12], ["Sud", 5]]
    assert "region" in llm.prompts[0][1]

    assert [t["table"] for t in api.get("/api/uploads").json()] == ["sales"]
    assert api.delete("/api/uploads/sales").status_code == 204
    assert api.delete("/api/uploads/sales").status_code == 404


def test_upload_size_limit(make_client: Callable[..., TestClient], settings: Settings) -> None:
    client = make_client(settings.model_copy(update={"upload_max_mb": 1}))
    big = b"x\n" + b"1\n" * 600_000  # about 1.2 MB
    response = client.post("/api/uploads", files={"file": ("big.csv", big, "text/csv")})
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"


def test_upload_rejects_unknown_types(api: TestClient) -> None:
    response = api.post("/api/uploads", files={"file": ("run.sh", b"echo", "text/plain")})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "upload_failed"
