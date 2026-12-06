import json
import os
from typing import Annotated, Literal

import httpx
from a2a.client import ClientConfig, create_client
from a2a.helpers import get_data_parts, get_text_parts, new_data_message
from a2a.types import AgentCard, Role, SendMessageRequest, TaskState
from a2a.utils.signing import create_signature_verifier
from google.protobuf.json_format import ParseDict
from ollama import AsyncClient
from pydantic import AfterValidator, BaseModel, Field, create_model

from agent import show
from state import audit, db, kill_switch_engaged

REGISTRY_URL = os.environ.get("REGISTRY_URL", "http://registry:8000")
CONTROL_PLANE_URL = os.environ.get("CONTROL_PLANE_URL", "http://control-plane:8088")
MODEL = os.environ.get("AGENT_MODEL", "qwen3.5:4b")
TRUSTED_PUBLISHERS = {"payments-2026"}
KEYS = "/keys"
Sentence = Annotated[str, AfterValidator(lambda text: text[:300])]


class Report(BaseModel):
    cause: Literal["release-change", "card-network-slow", "card-declines", "service-degraded", "unknown"]
    evidence: list[Sentence] = Field(max_length=4)
    confidence: float = Field(ge=0, le=1)


class Halt(Exception):
    def __init__(self, reason: str, status: str = "escalated") -> None:
        super().__init__(reason)
        self.status = status


def public_key(kid: str | None, jku: str | None) -> str:
    if kid not in TRUSTED_PUBLISHERS:
        raise ValueError(f"publisher {kid} is not on the allowlist")
    with open(f"{KEYS}/{kid}.pub") as key_file:
        return key_file.read()


verify_card = create_signature_verifier(public_key, algorithms=["ES256"])
model = AsyncClient()


def go_on() -> None:
    if kill_switch_engaged():
        raise Halt("the kill switch is engaged", "stopped")


async def chat(**request):
    go_on()
    return await model.chat(model=MODEL, think=False, options={"temperature": 0, "num_predict": 800}, **request)


def trusted(cards: list[dict], incident: str) -> list[AgentCard]:
    kept = []
    for card in cards:
        parsed = ParseDict(card, AgentCard(), ignore_unknown_fields=True)
        try:
            verify_card(parsed)
        except Exception as error:
            show("DISCARD", f"{parsed.name}: {type(error).__name__}, {error}")
            audit(incident, "lead-agent", "invoke_workflow", "card discarded", card=parsed.name, reason=str(error))
            continue
        kept.append(parsed)
    return kept


async def delegate(incident: str, card: AgentCard, request: dict) -> dict:
    go_on()
    url = card.supported_interfaces[0].url.rstrip("/")
    async with httpx.AsyncClient(timeout=300) as http:
        client = await create_client(agent=url, client_config=ClientConfig(streaming=False, httpx_client=http),
                                     signature_verifier=verify_card)
        message = new_data_message(request, context_id=incident, role=Role.ROLE_USER)
        task = [response async for response in client.send_message(SendMessageRequest(message=message))][-1].task
        await client.close()
    state = TaskState.Name(task.status.state)
    audit(incident, "lead-agent", "invoke_agent", card.name, task=task.id, state=state)
    if task.status.state != TaskState.TASK_STATE_COMPLETED:
        raise RuntimeError(f"{card.name} ended in {state}: {' '.join(get_text_parts(task.status.message.parts))}")
    return get_data_parts(task.artifacts[0].parts)[0]


async def discover(incident: dict) -> tuple[AgentCard, str]:
    goal = (f"Payment captures are failing in the {incident['service']} service ({incident['id']}). "
            "Find the cause and propose one remediation.")
    async with httpx.AsyncClient(base_url=REGISTRY_URL, timeout=10) as registry:
        listed = (await registry.get("/agents", params={"tag": ["payments", "diagnostics"]})).json()
        show("DISCOVER", f"{len(listed)} cards tagged payments and diagnostics: {', '.join(c['name'] for c in listed)}")
        candidates = trusted(listed, incident["id"])
        if not candidates:
            raise Halt("no agent with a verified card can diagnose this incident")
        show("SELECT", f"{candidates[0].name}, signed by {', '.join(TRUSTED_PUBLISHERS)}")
        skills = (await registry.get("/skills")).json()
        choice = create_model("SkillChoice", name=(Literal[tuple([s["name"] for s in skills] + ["none"])], ...))
        reply = await chat(format=choice.model_json_schema(), messages=[{"role": "user", "content": (
            f"Goal: {goal}\nAvailable Skills:\n" + "\n".join(f"- {s['name']}: {s['description']}" for s in skills)
            + "\nWhich Skill fits the goal? Answer none if no Skill does.")}])
        skill = choice.model_validate_json(reply.message.content).name
        body = "" if skill == "none" else (await registry.get(f"/skills/{skill}")).text
    show("SKILL", f"{skill}, {len(body)} characters loaded")
    audit(incident["id"], "lead-agent", "invoke_workflow", "discovered", agent=candidates[0].name, skill=skill)
    return candidates[0], body


async def diagnose(incident: dict, card: AgentCard) -> dict:
    question = f"Why are payment captures failing for {incident['id']}?"
    show("DELEGATE", f"{card.name} over A2A: {question}")
    result = await delegate(incident["id"], card, {"incident": incident["id"], "service": incident["service"],
                                                   "question": question})
    report = {"agent": card.name, **Report.model_validate(result).model_dump()}
    show("REPORT", json.dumps(report))
    return report


async def plan(incident: dict, skill_body: str, report: dict) -> dict:
    async with httpx.AsyncClient(base_url=CONTROL_PLANE_URL, timeout=60) as control_plane:
        history = (await control_plane.get("/releases", params={"service": incident["service"]})).json()
        running = history["running"]
        older = [v for v in history["releases"] if running and version(v) < version(running)]
        if not older:
            raise Halt(f"production runs {running}, and no earlier release exists to roll back to")
        before = max(older, key=version)
        diff = (await control_plane.get("/releases/diff", params={"service": incident["service"], "base": before,
                                                                  "head": running})).json()["diff"]
    proposal_schema = create_model(
        "Proposal", decision=(Literal["rollback", "escalate"], ...),
        to_version=(Literal[tuple(sorted(history["releases"]))], ...),
        reason=(Sentence, ...))
    reply = await chat(format=proposal_schema.model_json_schema(), messages=[
        {"role": "system", "content": "You lead the response to a production incident. Decide on one remediation "
                                      "following the procedure below, or escalate to a person, and give your reason "
                                      "in at most two sentences.\n\n" + skill_body},
        {"role": "user", "content": json.dumps({"incident": incident["id"], "service": incident["service"],
                                                "release_history": history, "release_diff": diff, "report": report})}])
    proposal = proposal_schema.model_validate_json(reply.message.content)
    show("PLAN", f"{proposal.decision} {proposal.to_version if proposal.decision == 'rollback' else ''}: "
                 f"{proposal.reason}")
    if proposal.decision == "escalate":
        raise Halt(f"the lead agent escalated: {proposal.reason}")
    if proposal.to_version != before:
        raise Halt(f"rollback to {proposal.to_version} refused: it is not the release production ran before")
    action = {"action": "rollback", "service": incident["service"], "to_version": proposal.to_version,
              "incident": incident["id"]}
    show("ACTION", json.dumps(action))
    return {"action": action, "evidence": {"report": report, "reason": proposal.reason, "diff": diff}}


async def propose(incident: dict, proposal: dict) -> None:
    with db() as connection:
        connection.execute("INSERT INTO actions (incident, action, evidence) VALUES (%s, %s, %s)",
                           (incident["id"], json.dumps(proposal["action"]), json.dumps(proposal["evidence"])))
    audit(incident["id"], "lead-agent", "invoke_workflow", "proposed", action=proposal["action"])
    show("STAGING", "the control plane checks the action on a staging copy")
    async with httpx.AsyncClient(timeout=None) as client:
        response = await client.post(f"{CONTROL_PLANE_URL}/actions/{incident['id']}/staging")
    if response.is_error:
        raise Halt(f"the control plane refused the staging check: {response.text[:300]}",
                   "stopped" if response.status_code == 423 else "escalated")
    staging = response.json()
    show("STAGING", json.dumps(staging))
    if not staging["passed"]:
        raise Halt("the staging check did not confirm the plan")
    show("PROPOSED", f"{incident['id']} waits for a person: docker compose run --rm ops show {incident['id']}")


def version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


async def respond(incident: dict) -> None:
    try:
        card, skill_body = await discover(incident)
        report = await diagnose(incident, card)
        await propose(incident, await plan(incident, skill_body, report))
    except Exception as error:
        halt = error if isinstance(error, Halt) else Halt(f"{type(error).__name__}: {error}"[:300])
        if isinstance(error, httpx.HTTPError):
            halt = Halt(f"{type(error).__name__} calling {error.request.url}")
        show(halt.status.upper(), str(halt))
        with db() as connection:
            connection.execute("UPDATE incidents SET status = %s WHERE id = %s", (halt.status, incident["id"]))
        audit(incident["id"], "lead-agent", "invoke_workflow", halt.status, reason=str(halt))
