"""Example question and SQL pairs, loaded per connection from ``examples/<name>.toml``.

Examples are data, not code, so the app stays independent of any particular schema.
"""

import logging
import tomllib
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Example:
    """A question and the SQL that answers it."""

    question: str
    sql: str


def load_examples(examples_dir: Path, connection: str) -> list[Example]:
    """Load the examples for one connection.

    Args:
        examples_dir: Folder holding ``<connection>.toml`` files.
        connection: Connection name.

    Returns:
        The examples, or an empty list if the file does not exist or is invalid.
    """
    path = examples_dir / f"{connection}.toml"
    if not path.is_file():
        return []
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        logger.warning("Ignoring invalid examples file %s: %s", path.name, exc)
        return []
    examples = []
    for entry in data.get("example", []):
        question, sql = entry.get("question"), entry.get("sql")
        if isinstance(question, str) and isinstance(sql, str) and question.strip() and sql.strip():
            examples.append(Example(question.strip(), sql.strip()))
    return examples
