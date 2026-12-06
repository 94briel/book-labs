import os
from datetime import date
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Query
from ollama import AsyncClient
from pgvector import Vector
from pgvector.psycopg import register_vector

from ingest import EMBEDDING_MODEL
from state import db

READERS = {
    "compliance-lead": {"carrier", "payments"},  # acts for the compliance officer, who may read both agreements
    "shipment-evidence": {"carrier"},
    "settlement-evidence": {"payments"},
}

app = FastAPI(title="Agreement retrieval")
model = AsyncClient()


@app.get("/search")
async def search(q: Annotated[str, Query(min_length=3, max_length=300)], label: Literal["carrier", "payments"],
                 on: date, identity: Annotated[str, Header(alias="X-Agent-Identity")],
                 k: Annotated[int, Query(ge=1, le=5)] = 2) -> list[dict]:
    if label not in READERS.get(identity, set()):
        raise HTTPException(status_code=403, detail=f"{identity} may not read agreements labelled {label}")
    vector = Vector((await model.embed(model=EMBEDDING_MODEL, input=f"search_query: {q}")).embeddings[0])
    with db() as connection:
        register_vector(connection)
        return connection.execute(
            "SELECT agreement, version, clause, title, label, effective_from, effective_to, text, sha256, ingested_at, "
            "round((embedding <=> %(vector)s)::numeric, 3) AS distance FROM agreement_chunks "
            "WHERE label = %(label)s AND effective_from <= %(on)s AND (effective_to IS NULL OR %(on)s < effective_to) "
            "ORDER BY embedding <=> %(vector)s LIMIT %(k)s",
            {"vector": vector, "label": label, "on": on, "k": k}).fetchall()
