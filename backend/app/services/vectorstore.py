"""Chroma-backed vector index, one collection per connection.

Each collection stores table descriptions and example questions with their embeddings.
The collection remembers the schema fingerprint and embedding model it was built from and
is rebuilt automatically when either changes.
"""

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)

DocKind = Literal["table", "example"]


@dataclass(frozen=True)
class IndexedDoc:
    """A document to index: a table description or an example question."""

    id: str
    kind: DocKind
    text: str


def _collection_name(connection: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "-", connection).strip("-._") or "default"
    return f"easyquery-{cleaned}"[:60]


class VectorStore:
    """Thin wrapper over a persistent Chroma client."""

    def __init__(self, path: Path | None) -> None:
        """Open (or create) the store.

        Args:
            path: Folder to persist to. ``None`` keeps everything in memory (tests).
        """
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        settings = ChromaSettings(anonymized_telemetry=False, allow_reset=False)
        if path is None:
            self._client: Any = chromadb.EphemeralClient(settings=settings)
        else:
            path.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(path), settings=settings)

    def ensure_index(
        self,
        connection: str,
        *,
        version: str,
        docs: list[IndexedDoc],
        embeddings: list[list[float]] | None = None,
        embed: Any = None,
    ) -> bool:
        """Make sure the connection's collection matches ``version``; rebuild if not.

        Args:
            connection: Connection name.
            version: Schema fingerprint plus embedding model; any change forces a rebuild.
            docs: Documents to index.
            embeddings: Precomputed embeddings for ``docs``.
            embed: Callable ``(texts) -> embeddings`` used when ``embeddings`` is None and
                a rebuild is needed. Lets callers skip embedding when nothing changed.

        Returns:
            True if the index was rebuilt.
        """
        name = _collection_name(connection)
        existing = {c.name for c in self._client.list_collections()}
        if name in existing:
            collection = self._client.get_collection(name, embedding_function=None)
            if (collection.metadata or {}).get("version") == version and collection.count() == len(
                docs
            ):
                return False
            self._client.delete_collection(name)
        if embeddings is None:
            embeddings = embed([d.text for d in docs]) if docs else []
        collection = self._client.create_collection(
            name,
            embedding_function=None,
            metadata={"hnsw:space": "cosine", "version": version},
        )
        if docs:
            collection.add(
                ids=[d.id for d in docs],
                documents=[d.text for d in docs],
                metadatas=[{"kind": d.kind} for d in docs],
                embeddings=embeddings,
            )
        logger.info("Indexed %d documents for connection %r", len(docs), connection)
        return True

    def search(
        self, connection: str, query_embedding: list[float], kind: DocKind, limit: int
    ) -> list[tuple[str, float]]:
        """Return ``(doc_id, similarity)`` pairs, most similar first. Similarity is 0..1."""
        if limit <= 0:
            return []
        collection = self._client.get_collection(
            _collection_name(connection), embedding_function=None
        )
        result = collection.query(
            query_embeddings=[query_embedding], n_results=limit, where={"kind": kind}
        )
        ids = result.get("ids") or [[]]
        distances = result.get("distances") or [[]]
        return [
            (doc_id, max(0.0, 1.0 - float(dist)))
            for doc_id, dist in zip(ids[0], distances[0], strict=False)
        ]

    def drop(self, connection: str) -> None:
        """Delete a connection's collection if it exists."""
        name = _collection_name(connection)
        if name in {c.name for c in self._client.list_collections()}:
            self._client.delete_collection(name)
