"""Retrieval on a generic schema (not the demo): values, joins, examples, vectors."""

import hashlib

import pytest

from app.db.introspection import ColumnInfo, SchemaInfo, TableInfo
from app.services.examples import Example
from app.services.retrieval import SchemaRetriever, describe_table
from app.services.vectorstore import VectorStore


def _col(name: str, **kwargs: object) -> ColumnInfo:
    return ColumnInfo(name, kwargs.pop("type", "integer"), nullable=False, **kwargs)  # type: ignore[arg-type]


SCHEMA = SchemaInfo(
    dialect="postgresql",
    tables=(
        TableInfo(
            "authors",
            (
                _col("id", primary_key=True),
                _col("name", type="varchar", sample_values=("Chinua Achebe", "Ursula Le Guin")),
            ),
            comment="People who wrote books.",
        ),
        TableInfo(
            "books",
            (
                _col("id", primary_key=True),
                _col("title", type="varchar"),
                _col(
                    "genre", type="varchar", sample_values=("Fantasy", "Science Fiction", "Fiction")
                ),
                _col("author_id", references="authors.id"),
            ),
            comment="Books in the catalogue.",
        ),
        TableInfo(
            "loans",
            (
                _col("id", primary_key=True),
                _col("book_id", references="books.id"),
                _col("member_id", references="members.id"),
                _col("borrowed_on", type="date", comment="Day the book was borrowed."),
            ),
            comment="Each time a member borrowed a book.",
        ),
        TableInfo(
            "members",
            (
                _col("id", primary_key=True),
                _col("city", type="varchar", sample_values=("Lagos", "Portland")),
            ),
            comment="Library members.",
        ),
        TableInfo(
            "staff",
            (_col("id", primary_key=True), _col("role", type="varchar")),
            comment="Library employees.",
        ),
    ),
)
EXAMPLES = [
    Example("How many books are there?", "SELECT COUNT(*) FROM books"),
    Example("Which members live in Lagos?", "SELECT * FROM members WHERE city = 'Lagos'"),
    Example(
        "Loans per month", "SELECT date_trunc('month', borrowed_on), COUNT(*) FROM loans GROUP BY 1"
    ),
]


def keyword_retriever(**kwargs: int) -> SchemaRetriever:
    return SchemaRetriever("lib", SCHEMA, EXAMPLES, embedder=None, store=None, **kwargs)


def test_value_hints_use_exact_database_values() -> None:
    ctx = keyword_retriever().retrieve("how many ursula le guin books were borrowed")
    assert [(h.table, h.column, h.value) for h in ctx.value_hints] == [
        ("authors", "name", "Ursula Le Guin")
    ]


def test_longest_value_match_wins() -> None:
    ctx = keyword_retriever().retrieve("count science fiction books")
    assert [h.value for h in ctx.value_hints] == ["Science Fiction"]  # not also "Fiction"


def test_plural_and_case_tolerant_values() -> None:
    ctx = keyword_retriever().retrieve("FANTASY titles")
    assert [h.value for h in ctx.value_hints] == ["Fantasy"]


def test_join_path_adds_intermediate_tables() -> None:
    ctx = keyword_retriever().retrieve("Which Ursula Le Guin books were borrowed in Portland?")
    names = ctx.table_names()
    assert {"authors", "members"} <= set(names)
    # books and loans are needed to join authors to members.
    assert {"books", "loans"} <= set(names)
    assert "books.author_id = authors.id" in ctx.join_hints
    assert "loans.member_id = members.id" in ctx.join_hints
    assert "staff" not in names


def test_examples_ranked_by_keyword_overlap() -> None:
    ctx = keyword_retriever().retrieve("which members are in Portland")
    assert ctx.examples[0].question == "Which members live in Lagos?"


def test_top_examples_zero_disables_examples() -> None:
    assert keyword_retriever(top_examples=0).retrieve("books").examples == []


def test_describe_table_mentions_columns_and_values() -> None:
    text = describe_table(SCHEMA.table("authors"))
    assert "Table authors." in text and "Ursula Le Guin" in text


class FakeEmbedder:
    """Deterministic bag-of-words hashing embedder for tests."""

    name = "fake-embedder"
    dims = 64

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dims
        for word in text.lower().split():
            vec[int(hashlib.md5(word.strip(".,?").encode()).hexdigest(), 16) % self.dims] += 1.0  # noqa: S324
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


@pytest.fixture
def hybrid() -> SchemaRetriever:
    retriever = SchemaRetriever(
        "lib", SCHEMA, EXAMPLES, embedder=FakeEmbedder(), store=VectorStore(None)
    )
    assert retriever.build_index() is True
    return retriever


def test_hybrid_retrieval_uses_vector_store(hybrid: SchemaRetriever) -> None:
    assert hybrid.uses_embeddings
    ctx = hybrid.retrieve("Which staff employees have the librarian role?")
    assert ctx.table_names()[0] == "staff"
    assert hybrid.build_index() is False  # unchanged schema, no rebuild


def test_index_version_changes_with_examples() -> None:
    a = keyword_retriever().index_version()
    b = SchemaRetriever("lib", SCHEMA, EXAMPLES[:1], embedder=None, store=None).index_version()
    assert a != b
