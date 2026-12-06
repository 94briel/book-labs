import hashlib
import os
from pathlib import Path

from ollama import Client
from pgvector import Vector
from pgvector.psycopg import register_vector

from agent import show
from state import db

AGREEMENTS = Path(os.environ.get("AGREEMENTS", "/agreements"))
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "nomic-embed-text")


def parse(path: Path) -> tuple[dict, list[tuple[str, str, str]]]:
    _, head, body = path.read_text().split("---\n", 2)
    meta = dict(line.split(": ", 1) for line in head.splitlines())
    clauses = []
    for block in body.split("\n### ")[1:]:
        heading, _, text = block.partition("\n")
        number, _, title = heading.partition(" ")
        clauses.append((number, title, text.strip()))
    return meta, clauses


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def ingest() -> None:
    model = Client()
    with db() as connection:
        register_vector(connection)
        for path in sorted(AGREEMENTS.glob("*.md")):
            meta, clauses = parse(path)
            for number, title, text in clauses:
                cite = f"{meta['agreement']} v{meta['version']} §{number}"
                stored = connection.execute("SELECT sha256 FROM agreement_chunks WHERE agreement = %s AND version = %s "
                                            "AND clause = %s", (meta["agreement"], meta["version"], number)).fetchone()
                if stored and stored["sha256"] == digest(text):
                    show("SKIP", f"{cite} is already ingested, unchanged")
                    continue
                if stored:
                    raise SystemExit(f"{cite} differs from the text ingested before; amend it as a new version")
                vector = model.embed(model=EMBEDDING_MODEL, input=f"search_document: {title}. {text}").embeddings[0]
                connection.execute(
                    "INSERT INTO agreement_chunks (agreement, version, clause, title, label, effective_from, effective_to, "
                    "text, sha256, embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (meta["agreement"], meta["version"], number, title, meta["label"], meta["effective_from"],
                     meta.get("effective_to"), text, digest(text), Vector(vector)))
                show("INGEST", f"{cite} {title}: label {meta['label']}, in effect {meta['effective_from']} to "
                               f"{meta.get('effective_to', 'now')}, {len(vector)} dimensions")


if __name__ == "__main__":
    ingest()
