"""Command line entry point: ``python -m seed``.

Examples:
    python -m seed                 # reseed with settings from .env
    python -m seed --scale 0.1     # small, fast dataset
    python -m seed --dry-run       # generate and summarise without touching the database
"""

import argparse
import sys
import time

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from seed.config import SeedSettings
from seed.facts import example_questions
from seed.generate import Dataset, fingerprint, generate
from seed.load import configure_reader_role, load_dataset, wait_for_database


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m seed", description="Create and fill the demo clothing-store database."
    )
    parser.add_argument("--scale", type=float, help="Row-count multiplier (overrides SEED_SCALE).")
    parser.add_argument("--random-seed", type=int, help="Random seed (overrides SEED_RANDOM_SEED).")
    parser.add_argument(
        "--dry-run", action="store_true", help="Generate and summarise only; no database."
    )
    return parser.parse_args(argv)


def _summarise(dataset: Dataset) -> None:
    print("Rows generated:")
    for table, rows in dataset.items():
        print(f"  {table:<18} {len(rows):>8,}")
    print(f"Fingerprint: {fingerprint(dataset)}")


def main(argv: list[str] | None = None) -> int:
    """Run the seed. Returns a process exit code."""
    args = _parse_args(argv)
    settings = SeedSettings()
    scale = args.scale if args.scale is not None else settings.seed_scale
    random_seed = args.random_seed if args.random_seed is not None else settings.seed_random_seed

    started = time.perf_counter()
    print(f"Generating clothing-store data (seed={random_seed}, scale={scale})...")
    dataset = generate(random_seed=random_seed, scale=scale)
    _summarise(dataset)

    if not args.dry_run:
        url = settings.admin_url()
        print(f"Loading into {url.render_as_string(hide_password=True)} ...")
        engine = create_engine(url)
        try:
            wait_for_database(engine)
            load_dataset(engine, dataset)
            configure_reader_role(
                engine,
                role=settings.demo_db_reader_user,
                password=settings.demo_db_reader_password.get_secret_value(),
                database=settings.demo_db_name,
                statement_timeout_seconds=settings.query_timeout_seconds,
            )
        except OperationalError as exc:
            print(
                "\nCould not reach the demo database. Start it with `task dev` "
                f"(or `docker compose up -d db`) and try again.\n{type(exc).__name__}",
                file=sys.stderr,
            )
            return 1
        finally:
            engine.dispose()
        print(f"Read-only role '{settings.demo_db_reader_user}' is ready.")

    print("\nTry asking:")
    for question, answer in example_questions(dataset):
        print(f"  - {question}  ->  {answer}")
    print(f"\nDone in {time.perf_counter() - started:.1f}s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
