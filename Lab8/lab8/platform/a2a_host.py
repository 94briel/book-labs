import asyncio
import os
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
import uvicorn
from a2a.helpers import get_data_parts, new_data_part, new_task_from_user_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from a2a.utils.signing import create_agent_card_signer
from google.protobuf.json_format import MessageToDict
from starlette.applications import Starlette
from starlette.routing import Mount

REGISTRY_URL = os.environ.get("REGISTRY_URL", "http://registry:8000")
HOST = os.environ["AGENT_HOST"]


class Refused(Exception):
    pass


@dataclass
class Agent:
    path: str
    name: str
    description: str
    version: str
    skill: dict
    handle: Callable[[dict], Awaitable[dict]]


class Runner(AgentExecutor):
    def __init__(self, agent: Agent) -> None:
        self.agent = agent

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task or new_task_from_user_message(context.message)
        await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue=event_queue, task_id=task.id, context_id=task.context_id)
        print(f"[{self.agent.name}] task {task.id} for {task.context_id}", flush=True)
        try:
            result = await self.agent.handle(get_data_parts(context.message.parts)[0])
        except Refused as reason:
            await updater.reject(updater.new_agent_message([new_text_part(str(reason))]))
            return
        except Exception as error:
            await updater.failed(updater.new_agent_message([new_text_part(f"{type(error).__name__}: {error}")]))
            return
        await updater.add_artifact(parts=[new_data_part(result)])
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise Refused("these agents finish or fail each task; they do not cancel one")


def signed_card(agent: Agent, kid: str, private_key: bytes) -> AgentCard:
    card = AgentCard(
        name=agent.name,
        description=agent.description,
        version=agent.version,
        supported_interfaces=[AgentInterface(url=f"http://{HOST}:8000/{agent.path}/", protocol_binding="JSONRPC",
                                             protocol_version="1.0")],
        capabilities=AgentCapabilities(streaming=True, extended_agent_card=False),
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        skills=[AgentSkill(**agent.skill)],
    )
    return create_agent_card_signer(private_key, {"alg": "ES256", "kid": kid, "typ": None})(card)


async def keep_registered(cards: list[dict]) -> None:
    while True:
        async with httpx.AsyncClient(timeout=5) as client:
            for card in cards:
                try:
                    (await client.post(f"{REGISTRY_URL}/agents", json=card)).raise_for_status()
                except httpx.HTTPError as error:
                    print(f"[a2a-host] could not register {card['name']} ({type(error).__name__})", flush=True)
        await asyncio.sleep(60)


def serve(kid: str, agents: list[Agent]) -> None:
    with open(f"/keys/{kid}.pem", "rb") as key_file:
        private_key = key_file.read()
    routes, cards = [], []
    for agent in agents:
        card = signed_card(agent, kid, private_key)
        handler = DefaultRequestHandler(agent_executor=Runner(agent), task_store=InMemoryTaskStore(), agent_card=card)
        routes.append(Mount(f"/{agent.path}", routes=create_agent_card_routes(card) + create_jsonrpc_routes(handler, rpc_url="/")))
        cards.append(MessageToDict(card))

    @asynccontextmanager
    async def lifespan(app):
        registration = asyncio.create_task(keep_registered(cards))
        yield
        registration.cancel()

    uvicorn.run(Starlette(routes=routes, lifespan=lifespan), host="0.0.0.0", port=8000, log_level="warning")
