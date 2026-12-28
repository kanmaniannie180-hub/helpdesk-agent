"""Policy retrieval: Markdown sections -> embeddings -> pgvector (cosine)."""
import hashlib
import re

import numpy as np
from pgvector.psycopg import register_vector_async
from psycopg_pool import AsyncConnectionPool

from . import config
from .llm import embedding_model


def load_chunks() -> list[dict]:
    """One chunk per '## section'. Sections are short, so no further splitting is needed."""
    chunks = []
    for path in sorted(config.POLICY_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = re.search(r"^# (.+)$", text, re.M)[1]
        for part in re.split(r"^## ", text, flags=re.M)[1:]:
            section, body = part.split("\n", 1)
            chunks.append({"source": path.name, "title": title, "section": section.strip(),
                           "content": body.strip()})
    return chunks


class PolicyStore:
    def __init__(self) -> None:
        self.embeddings = embedding_model()
        self.pool = AsyncConnectionPool(config.RAG_DATABASE_URL, min_size=1, max_size=5,
                                        open=False, configure=register_vector_async)

    async def open(self) -> None:
        await self.pool.open(wait=True, timeout=30)
        await self.ingest()

    async def close(self) -> None:
        await self.pool.close()

    async def ingest(self) -> int:
        """(Re)build the index when the policies or the embedding model change."""
        chunks = load_chunks()
        digest = hashlib.sha256(
            repr((config.EMBEDDING_MODEL, config.LLM_BASE_URL, chunks)).encode()).hexdigest()
        async with self.pool.connection() as conn:
            await conn.execute("CREATE TABLE IF NOT EXISTS rag.meta (digest text)")
            row = await (await conn.execute("SELECT digest FROM rag.meta")).fetchone()
            if row and row[0] == digest:
                return 0
            vectors = await self.embeddings.aembed_documents(
                [f"{c['title']} - {c['section']}\n{c['content']}" for c in chunks])
            await conn.execute("DROP TABLE IF EXISTS rag.policy_chunks")
            await conn.execute(
                "CREATE TABLE rag.policy_chunks (id int PRIMARY KEY, source text, title text, "
                f"section text, content text, embedding vector({len(vectors[0])}))")
            for i, (c, v) in enumerate(zip(chunks, vectors, strict=True), 1):
                await conn.execute(
                    "INSERT INTO rag.policy_chunks VALUES (%s,%s,%s,%s,%s,%s)",
                    (i, c["source"], c["title"], c["section"], c["content"], np.array(v)))
            await conn.execute("DELETE FROM rag.meta")
            await conn.execute("INSERT INTO rag.meta VALUES (%s)", (digest,))
        return len(chunks)

    async def search(self, query: str) -> list[dict]:
        vector = np.array(await self.embeddings.aembed_query(query))
        # A few dozen rows: exact search is instant and has perfect recall, so no ANN index.
        async with self.pool.connection() as conn:
            rows = await (await conn.execute(
                "SELECT id, source, title, section, content, 1 - (embedding <=> %s) AS score "
                "FROM rag.policy_chunks ORDER BY embedding <=> %s LIMIT %s",
                (vector, vector, config.RAG_TOP_K))).fetchall()
        keys = ("id", "source", "title", "section", "content", "score")
        hits = [dict(zip(keys, r, strict=True)) for r in rows]
        return [h | {"id": f"P{h['id']}"} for h in hits if h["score"] >= config.RAG_MIN_SCORE]
