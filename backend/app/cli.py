"""Command line for trying Easy Query without the web UI.

Examples (inside the backend container, see ``task ask``):
    python -m app.cli ask How many Calvin Klein t-shirts were sold on November 28, 2025?
    python -m app.cli ask --debug Top 5 brands by revenue in 2025
    python -m app.cli ask --connection uploads What is the total amount by region?
    python -m app.cli index --connection sales
    python -m app.cli connections
    python -m app.cli secret-key
"""

import argparse
import asyncio
import json
import sys
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.db.crypto import generate_key
from app.models.query import QueryResponse
from app.services.container import build_services
from app.services.llm import build_provider
from app.services.query import QueryService

MAX_ROWS_SHOWN = 20
MAX_CELL_WIDTH = 40


def _cell(value: Any) -> str:
    text = "NULL" if value is None else str(value)
    return text if len(text) <= MAX_CELL_WIDTH else text[: MAX_CELL_WIDTH - 3] + "..."


def format_table(columns: list[str], rows: list[list[Any]]) -> str:
    """Render rows as a plain-text table."""
    cells = [[_cell(v) for v in row] for row in rows[:MAX_ROWS_SHOWN]]
    widths = [max([len(c)] + [len(r[i]) for r in cells]) for i, c in enumerate(columns)]
    line = "+".join("-" * (w + 2) for w in widths)
    out = [" | ".join(c.ljust(w) for c, w in zip(columns, widths, strict=True)), line]
    out += [" | ".join(v.ljust(w) for v, w in zip(r, widths, strict=True)) for r in cells]
    if len(rows) > MAX_ROWS_SHOWN:
        out.append(f"... {len(rows) - MAX_ROWS_SHOWN} more rows")
    return "\n".join(out)


def print_response(response: QueryResponse) -> None:
    """Print a query response for humans."""
    print(f"\nStatus: {response.status}   Model: {response.model}")
    if response.context:
        print(f"Tables: {', '.join(response.context.tables)}  ({response.context.retrieval_mode})")
        for hint in response.context.value_hints:
            print(f"Value:  {hint}")
    print(f"\nSQL:\n{response.sql or '(none)'}\n")
    if response.status == "ok":
        print(format_table(response.columns, response.rows))
        suffix = " (capped)" if response.truncated else ""
        print(f"\n{response.row_count} row(s){suffix}. {response.explanation or ''}")
    if response.message:
        print(response.message)
    if len(response.attempts) > 1:
        print(f"\nAttempts: {len(response.attempts)}")
        for i, attempt in enumerate(response.attempts, start=1):
            print(f"  {i}. {attempt.outcome}: {attempt.detail or ''}")
    t = response.timings
    print(
        f"\nTime: {t.total_ms:.0f} ms (retrieval {t.retrieval_ms:.0f}, "
        f"model {t.generation_ms:.0f}, database {t.execution_ms:.0f})"
    )
    if response.debug:
        print("\n--- prompt sent to the model ---")
        print(response.debug.user_prompt)
        print("\n--- raw replies ---")
        for reply in response.debug.raw_responses:
            print(reply)


async def _run(args: argparse.Namespace) -> int:
    if args.command == "secret-key":
        print(generate_key())
        return 0
    settings = get_settings()
    try:
        services = build_services(settings)
    except AppError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return 1
    registry, retrieval = services.registry, services.retrieval
    try:
        if args.command == "connections":
            for info in services.onboarding.list_connections(settings.local_user):
                print(f"{info.name:<20} {info.dialect:<11} {info.source:<8} {info.location}")
            return 0
        if args.command == "index":
            retriever = await retrieval.get(args.connection, refresh=True)
            mode = "hybrid" if retriever.uses_embeddings else "keyword"
            print(
                f"Indexed {len(retriever.schema.tables)} tables and "
                f"{len(retriever.examples)} examples for '{args.connection}' ({mode} retrieval)."
            )
            return 0
        question = " ".join(args.question).strip()
        async with httpx.AsyncClient() as client:
            service = QueryService(settings, registry, retrieval, build_provider(settings, client))
            response = await service.ask(question, args.connection, debug=args.debug)
        if args.json:
            print(json.dumps(response.model_dump(), indent=2, default=str))
        else:
            print_response(response)
        return 0 if response.status in ("ok", "needs_approval") else 2
    except AppError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return 1
    finally:
        services.close()


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``python -m app.cli``."""
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__.splitlines()[0])
    target = argparse.ArgumentParser(add_help=False)
    target.add_argument("--connection", default="demo", help="Connection name (default: demo).")
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", parents=[target], help="Ask a question in plain English.")
    ask.add_argument("question", nargs="+", help="The question. Quotes are optional.")
    ask.add_argument("--debug", action="store_true", help="Also print the prompt and raw reply.")
    ask.add_argument("--json", action="store_true", help="Print the full JSON response.")
    sub.add_parser(
        "index", parents=[target], help="Rebuild the retrieval index (downloads the model once)."
    )
    sub.add_parser("connections", help="List the connections you can query.")
    sub.add_parser("secret-key", help="Print a new random SECRET_KEY for .env.")
    args = parser.parse_args(argv)
    configure_logging("WARNING")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())
