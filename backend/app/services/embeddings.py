"""Text embeddings for retrieval.

The default is fastembed with ``BAAI/bge-small-en-v1.5``: a small (about 70 MB) model that
runs on CPU and is downloaded once into ``data/models``. If it cannot be loaded (for
example on a machine with no internet on first run), retrieval falls back to keyword
matching alone, so Easy Query keeps working with slightly weaker table selection.
"""

import logging
from pathlib import Path
from typing import Protocol

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    """Turns text into vectors. Similar meaning gives nearby vectors."""

    @property
    def name(self) -> str:
        """Identifier stored with the index, so a model change triggers a rebuild."""
        ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed texts to be searched (tables, examples)."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """Embed a user question."""
        ...


class FastEmbedEmbedder:
    """fastembed-backed embedder. Loads the model on construction."""

    def __init__(self, model_name: str, cache_dir: Path) -> None:
        """Load (and on first use download) the model.

        Raises:
            Exception: Whatever fastembed raises when the model cannot be loaded.
        """
        from fastembed import TextEmbedding

        cache_dir.mkdir(parents=True, exist_ok=True)
        self._model_name = model_name
        self._model = TextEmbedding(model_name=model_name, cache_dir=str(cache_dir))

    @property
    def name(self) -> str:
        """Model name."""
        return self._model_name

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed passages."""
        vectors: list[list[float]] = [v.tolist() for v in self._model.passage_embed(texts)]
        return vectors

    def embed_query(self, text: str) -> list[float]:
        """Embed a question (bge models use a query prefix; fastembed adds it)."""
        vector: list[float] = next(iter(self._model.query_embed(text))).tolist()
        return vector


def load_embedder(model_name: str, cache_dir: Path) -> Embedder | None:
    """Try to load the embedding model; return ``None`` (keyword-only retrieval) on failure.

    An empty ``model_name`` turns embeddings off without trying (offline machines, tests).
    """
    if not model_name.strip():
        logger.info("EMBEDDING_MODEL is empty; using keyword retrieval only.")
        return None
    try:
        logger.info("Loading embedding model %s (first run downloads it)...", model_name)
        return FastEmbedEmbedder(model_name, cache_dir)
    except Exception as exc:  # noqa: BLE001 - any failure means "fall back"
        logger.warning(
            "Embedding model unavailable (%s: %s). Using keyword retrieval only.",
            type(exc).__name__,
            str(exc).splitlines()[0][:200] if str(exc) else "",
        )
        return None
