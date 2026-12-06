import json
from pathlib import Path
from typing import Annotated

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import PlainTextResponse

SKILLS = Path(__file__).with_name("skills")

app = FastAPI(title="Agent registry and Skills index")
cards: dict[str, dict] = {}


@app.post("/agents", status_code=201)
def register(card: Annotated[dict, Body()]) -> dict:
    name = card.get("name")
    if not isinstance(name, str) or not 0 < len(name) <= 64:
        raise HTTPException(status_code=422, detail="A card needs a name of at most 64 characters")
    cards[json.dumps(card, sort_keys=True)] = card
    return {"registered": name}


@app.get("/agents")
def find_agents(tag: Annotated[list[str], Query()] = []) -> list[dict]:
    return [card for card in cards.values()
            if any(set(tag) <= set(skill.get("tags", [])) for skill in card.get("skills", []))]


def frontmatter(skill_file: Path) -> dict:
    fields = {}
    for line in skill_file.read_text().split("---")[1].splitlines():
        key, _, value = line.partition(":")
        if key in ("name", "description"):
            fields[key] = value.strip()
    return fields


@app.get("/skills")
def list_skills() -> list[dict]:
    return [{**frontmatter(path), "url": f"/skills/{path.parent.name}"} for path in sorted(SKILLS.glob("*/SKILL.md"))]


@app.get("/skills/{name}", response_class=PlainTextResponse)
def get_skill(name: str) -> str:
    if name not in {skill["name"] for skill in list_skills()}:
        raise HTTPException(status_code=404, detail=f"No Skill named {name}")
    return (SKILLS / name / "SKILL.md").read_text()
