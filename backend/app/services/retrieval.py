"""Retrieval: pick the schema and examples the LLM needs for one question.

Small local models write much better SQL from a short, precise prompt than from a whole
schema. For each question this module returns:

* **Value hints**: literal values from the question found in the database, e.g.
  ``"Calvin Klein" -> brands.name`` and ``"t-shirts" -> categories.name = 'T-Shirts'``.
* **Tables**: the most relevant tables (embedding similarity plus keyword overlap, with
  value-hint tables always included), expanded along foreign keys so every table needed
  to join them is present.
* **Join hints**: the foreign-key conditions between the chosen tables.
* **Examples**: the most similar example question and SQL pairs.

Nothing here is specific to the demo database.
"""

import hashlib
import re
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.db.introspection import ColumnInfo, SchemaInfo, TableInfo
from app.services.embeddings import Embedder
from app.services.examples import Example
from app.services.vectorstore import IndexedDoc, VectorStore

_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "i",
        "in",
        "is",
        "it",
        "many",
        "me",
        "much",
        "of",
        "on",
        "or",
        "show",
        "tell",
        "than",
        "that",
        "the",
        "their",
        "there",
        "these",
        "this",
        "to",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
        "list",
        "give",
        "get",
        "all",
        "each",
        "per",
        "any",
        "our",
        "my",
    ]
)
# Everyday analytics words mapped to words that tend to appear in schemas. Generic to
# business data, not to any one database; embeddings cover the rest.
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "sold": ("order", "sale", "quantity"),
    "sell": ("order", "sale", "quantity"),
    "selling": ("order", "sale", "quantity"),
    "sale": ("order",),
    "revenue": ("order", "total", "amount", "price"),
    "bought": ("order", "purchase"),
    "buy": ("order", "purchase"),
    "purchased": ("order", "purchase"),
    "spent": ("order", "total", "amount"),
    "spend": ("order", "total", "amount"),
    "earned": ("order", "total", "amount"),
    "income": ("order", "total", "amount"),
    "buyer": ("customer",),
    "shopper": ("customer",),
    "client": ("customer",),
    "inventory": ("stock",),
    "rated": ("rating", "review"),
    "rating": ("review",),
}
_TOKEN = re.compile(r"[a-z0-9]+")
_MIN_FUZZY_VALUE_LENGTH = 5
_RELATIVE_SCORE_FLOOR = 0.35
_MAX_NGRAM = 5
_VECTOR_WEIGHT = 0.6
_LEXICAL_WEIGHT = 0.4
_MAX_EXTRA_JOIN_TABLES = 4


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def _stem(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("es") and token[-3] in "sxz":
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _keywords(text: str, *, expand: bool = False) -> set[str]:
    words: set[str] = set()
    for token in _tokens(text.replace("_", " ")):
        if token not in _STOPWORDS:
            words.add(_stem(token))
            if expand:
                words.update(_SYNONYMS.get(token, ()))
    return words


@dataclass(frozen=True)
class ValueHint:
    """A literal from the question that exists in a column."""

    table: str
    column: str
    value: str
    matched_text: str


@dataclass
class RetrievedContext:
    """What the prompt builder needs for one question."""

    tables: list[TableInfo]
    value_hints: list[ValueHint] = field(default_factory=list)
    join_hints: list[str] = field(default_factory=list)
    examples: list[Example] = field(default_factory=list)
    table_scores: dict[str, float] = field(default_factory=dict)

    def table_names(self) -> list[str]:
        """Names of the chosen tables in prompt order."""
        return [t.name for t in self.tables]


def describe_table(table: TableInfo) -> str:
    """Plain-text description of a table, used for keyword and embedding search."""
    parts = [f"Table {table.name}."]
    if table.comment:
        parts.append(table.comment)
    for col in table.columns:
        piece = f"{col.name.replace('_', ' ')}"
        if col.comment:
            piece += f": {col.comment}"
        if col.sample_values:
            piece += f" Values: {', '.join(col.sample_values[:15])}."
        parts.append(piece)
    return " ".join(parts)


class _ValueIndex:
    """Finds column values mentioned in a question, longest match first."""

    def __init__(self, schema: SchemaInfo) -> None:
        self._by_key: dict[str, list[tuple[TableInfo, ColumnInfo, str]]] = {}
        for table in schema.tables:
            for col in table.columns:
                for value in col.sample_values:
                    key = "".join(_tokens(value))
                    if len(key) >= 3 and not key.isdigit():
                        self._by_key.setdefault(key, []).append((table, col, value))

    @staticmethod
    def _variants(key: str) -> set[str]:
        variants = {key}
        # Singular/plural tolerance only for longer words, so "top" never becomes "Tops".
        if len(key) >= _MIN_FUZZY_VALUE_LENGTH - 1:
            variants.add(key[:-1] if key.endswith("s") else key + "s")
        return {v for v in variants if v == key or len(v) >= _MIN_FUZZY_VALUE_LENGTH}

    def find(self, question: str) -> list[ValueHint]:
        tokens = _tokens(question)
        candidates: list[tuple[int, int, str]] = []
        for start in range(len(tokens)):
            for end in range(min(len(tokens), start + _MAX_NGRAM), start, -1):
                joined = "".join(tokens[start:end])
                for variant in self._variants(joined):
                    if variant in self._by_key:
                        candidates.append((start, end, variant))
        # Longest spans win; a shorter value inside a longer match is ignored
        # ("t-shirts" means T-Shirts, not Shirts).
        candidates.sort(key=lambda c: (-(c[1] - c[0]), c[0]))
        used: set[int] = set()
        hints: list[ValueHint] = []
        for start, end, key in candidates:
            span = set(range(start, end))
            if span & used:
                continue
            used |= span
            matched = " ".join(tokens[start:end])
            for table, col, value in self._by_key[key]:
                hints.append(ValueHint(table.name, col.name, value, matched))
        return hints


class SchemaRetriever:
    """Retrieval for one connection. Build once per schema version, query per question."""

    def __init__(
        self,
        connection: str,
        schema: SchemaInfo,
        examples: list[Example],
        *,
        embedder: Embedder | None,
        store: VectorStore | None,
        top_tables: int = 4,
        top_examples: int = 3,
    ) -> None:
        """Prepare keyword data and, when an embedder is available, the vector index."""
        self.connection = connection
        self.schema = schema
        self.examples = examples
        self._embedder = embedder if store is not None else None
        self._store = store if embedder is not None else None
        self._top_tables = top_tables
        self._top_examples = top_examples
        self._values = _ValueIndex(schema)
        self._table_keywords = {t.name: _keywords(describe_table(t)) for t in schema.tables}
        self._table_name_keywords = {t.name: _keywords(t.name) for t in schema.tables}
        self._example_keywords = [_keywords(e.question) for e in examples]
        self._graph = self._fk_graph(schema)

    @property
    def uses_embeddings(self) -> bool:
        """True when vector search is active (otherwise keyword-only)."""
        return self._store is not None

    def index_version(self) -> str:
        """Identifier of what the index was built from."""
        embedder = self._embedder.name if self._embedder else "none"
        examples = hashlib.sha256(
            "\n".join(f"{e.question}\n{e.sql}" for e in self.examples).encode()
        ).hexdigest()[:8]
        return f"{self.schema.fingerprint()}:{embedder}:{examples}"

    def documents(self) -> list[IndexedDoc]:
        """Documents to index: one per table and one per example question."""
        docs = [
            IndexedDoc(f"table:{t.name}", "table", describe_table(t)) for t in self.schema.tables
        ]
        docs += [
            IndexedDoc(f"example:{i}", "example", e.question) for i, e in enumerate(self.examples)
        ]
        return docs

    def build_index(self) -> bool:
        """Create or refresh the vector index. Returns True if it was rebuilt."""
        if self._store is None or self._embedder is None:
            return False
        return self._store.ensure_index(
            self.connection,
            version=self.index_version(),
            docs=self.documents(),
            embed=self._embedder.embed_documents,
        )

    # ------------------------------------------------------------------ retrieval

    def retrieve(self, question: str) -> RetrievedContext:
        """Choose tables, hints and examples for a question."""
        hints = self._values.find(question)
        query_vector = self._embedder.embed_query(question) if self._embedder else None
        scores = self._score_tables(question, query_vector)

        forced = list(dict.fromkeys(h.table for h in hints))
        ranked = [name for name, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))]
        best = max(scores.values(), default=0.0)
        chosen = list(forced)
        for name in ranked:
            if len(chosen) >= max(self._top_tables, len(forced)):
                break
            if (
                name not in chosen
                and scores[name] > 0
                and scores[name] >= _RELATIVE_SCORE_FLOOR * best
            ):
                chosen.append(name)
        if not chosen and ranked:
            chosen = ranked[: self._top_tables]

        connected = self._connect(chosen)
        tables = [self.schema.table(name) for name in connected]
        return RetrievedContext(
            tables=tables,
            value_hints=hints,
            join_hints=self._join_hints(connected),
            examples=self._pick_examples(question, query_vector),
            table_scores={name: round(scores.get(name, 0.0), 3) for name in connected},
        )

    def _score_tables(self, question: str, query_vector: list[float] | None) -> dict[str, float]:
        words = _keywords(question, expand=True)
        lexical: dict[str, float] = {}
        for name, keywords in self._table_keywords.items():
            overlap = len(words & keywords)
            name_bonus = 1.0 if words & self._table_name_keywords[name] else 0.0
            lexical[name] = (overlap + 2 * name_bonus) / (len(words) + 2) if words else 0.0
        if query_vector is None or self._store is None:
            return lexical
        vector = dict.fromkeys(lexical, 0.0)
        for doc_id, similarity in self._store.search(
            self.connection, query_vector, "table", len(self.schema.tables)
        ):
            vector[doc_id.removeprefix("table:")] = similarity
        return {
            name: _VECTOR_WEIGHT * vector[name] + _LEXICAL_WEIGHT * lexical[name]
            for name in lexical
        }

    def _pick_examples(self, question: str, query_vector: list[float] | None) -> list[Example]:
        if not self.examples or self._top_examples == 0:
            return []
        if query_vector is not None and self._store is not None:
            hits = self._store.search(self.connection, query_vector, "example", self._top_examples)
            return [self.examples[int(doc_id.split(":", 1)[1])] for doc_id, _ in hits]
        words = _keywords(question)
        ranked = sorted(
            range(len(self.examples)),
            key=lambda i: (-len(words & self._example_keywords[i]), i),
        )
        return [self.examples[i] for i in ranked[: self._top_examples]]

    # ------------------------------------------------------------------ joins

    @staticmethod
    def _fk_graph(schema: SchemaInfo) -> dict[str, set[str]]:
        graph: dict[str, set[str]] = {t.name: set() for t in schema.tables}
        for table in schema.tables:
            for _, ref_table, _ in table.foreign_keys():
                if ref_table in graph and ref_table != table.name:
                    graph[table.name].add(ref_table)
                    graph[ref_table].add(table.name)
        return graph

    def _shortest_path(self, sources: set[str], target: str) -> list[str]:
        queue: deque[str] = deque([target])
        previous: dict[str, str | None] = {target: None}
        while queue:
            node = queue.popleft()
            if node in sources:
                path = []
                step: str | None = node
                while step is not None:
                    path.append(step)
                    step = previous[step]
                return path
            for neighbour in sorted(self._graph.get(node, ())):
                if neighbour not in previous:
                    previous[neighbour] = node
                    queue.append(neighbour)
        return []

    def _connect(self, chosen: list[str]) -> list[str]:
        """Add the intermediate tables needed to join the chosen ones."""
        if len(chosen) <= 1:
            return chosen
        result = [chosen[0]]
        added = 0
        for table in chosen[1:]:
            if table in result:
                continue
            path = self._shortest_path(set(result), table)
            for step in reversed(path):
                if step not in result:
                    if step != table:
                        if added >= _MAX_EXTRA_JOIN_TABLES:
                            continue
                        added += 1
                    result.append(step)
            if table not in result:
                result.append(table)
        return result

    def _join_hints(self, tables: Iterable[str]) -> list[str]:
        names = set(tables)
        hints = []
        for table in self.schema.tables:
            if table.name not in names:
                continue
            for column, ref_table, ref_column in table.foreign_keys():
                if ref_table in names:
                    hints.append(f"{table.name}.{column} = {ref_table}.{ref_column}")
        return hints
