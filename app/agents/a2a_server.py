
"""A2A server exposing the existing research pipeline agents."""

import asyncio
from typing import Any, Callable

from google.protobuf.json_format import MessageToDict, ParseDict
from google.protobuf.struct_pb2 import Value

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.fastapi_routes import add_a2a_routes_to_fastapi
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import (
    AgentCard,
    AgentCapabilities,
    AgentInterface,
    AgentSkill,
    Part,
    Task,
    TaskStatus,
    TaskState,
)

from app.utils.logger import logger

def run_researcher(state):
    from app.agents.researcher import researcher_node
    return researcher_node(state)


def run_synthesizer(state):
    from app.agents.synthesizer import synthesizer_node
    return synthesizer_node(state)


def run_report_builder(state):
    from app.agents.report_builder import report_builder_node
    return report_builder_node(state)


BASE_PATH = "/api/v1/internal/agents"
PROTOCOL_VERSION = "1.0"


class ExistingAgentExecutor(AgentExecutor):
    """Adapt an existing LangGraph node to the A2A execution interface."""

    def __init__(self, agent_name: str, node: Callable):
        self.agent_name = agent_name
        self.node = node

    async def execute(
        self,
        context: RequestContext,
        event_queue: EventQueue,
    ) -> None:
        updater = TaskUpdater(
            event_queue,
            context.task_id,
            context.context_id,
        )

        try:
            if context.message is None:
                raise ValueError("A2A message is required")

            state: dict[str, Any] = {}

            for part in context.message.parts:
                if part.HasField("data"):
                    state = MessageToDict(part.data)
                    break

            if not state:
                raise ValueError("A JSON data payload is required")

            logger.info("A2A execution started: %s", self.agent_name)

            # Create the initial task before sending status updates.
            initial_task = Task(
                id=context.task_id,
                context_id=context.context_id,
                status=TaskStatus(
                    state=TaskState.TASK_STATE_SUBMITTED,
                ),
                history=[context.message],
            )

            await event_queue.enqueue_event(initial_task)
            await updater.start_work()

            # Run the existing LangGraph agent node.
            result = await asyncio.to_thread(self.node, state)

            if not isinstance(result, dict):
                raise TypeError(
                    "Agent must return a JSON-compatible dictionary"
                )

            payload = Value()
            ParseDict(result, payload)

            await updater.add_artifact(
                parts=[Part(data=payload)],
                name=f"{self.agent_name}-result",
            )

            await updater.complete()

            logger.info("A2A execution completed: %s", self.agent_name)

        except Exception:
            logger.exception("A2A execution failed: %s", self.agent_name)
            await updater.failed()

    async def cancel(
        self,
        context: RequestContext,
        event_queue: EventQueue,
    ) -> None:
        logger.info("A2A cancellation requested: %s", self.agent_name)


def _build_agent(
    name: str,
    description: str,
    endpoint: str,
    node: Callable,
    skill_id: str,
    skill_description: str,
):
    rpc_url = f"{BASE_PATH}/{endpoint}"

    card = AgentCard(
        name=name,
        description=description,
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(
                url=rpc_url,
                protocol_binding="JSONRPC",
                protocol_version=PROTOCOL_VERSION,
            )
        ],
        capabilities=AgentCapabilities(
            streaming=False,
            push_notifications=False,
        ),
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        skills=[
            AgentSkill(
                id=skill_id,
                name=name,
                description=skill_description,
                tags=["research", "AI", "agent"],
                input_modes=["application/json"],
                output_modes=["application/json"],
            )
        ],
    )

    executor = ExistingAgentExecutor(endpoint, node)

    handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )

    card_routes = create_agent_card_routes(
        card,
        card_url=f"{rpc_url}/.well-known/agent-card.json",
    )

    rpc_routes = create_jsonrpc_routes(
        request_handler=handler,
        rpc_url=rpc_url,
    )

    return card_routes, rpc_routes


def register_a2a_agents(app) -> None:
    """Register all three A2A agents on the FastAPI application."""

    agents = [
        (
            "Researcher Agent",
            "Searches the web and collects research sources.",
            "researcher",
            run_researcher,
            "web-research",
            "Search the web and collect relevant research results.",
        ),
        (
            "Synthesizer Agent",
            "Synthesizes research findings using the configured LLM.",
            "synthesizer",
            run_synthesizer,
            "research-synthesis",
            "Synthesize collected research into a coherent summary.",
        ),
        (
            "Report Builder Agent",
            "Creates a structured research report from synthesized findings.",
            "report-builder",
            run_report_builder,
            "report-generation",
            "Generate a structured report from research findings.",
        ),
    ]

    all_card_routes = []
    all_rpc_routes = []

    for name, description, endpoint, node, skill_id, skill_description in agents:
        card_routes, rpc_routes = _build_agent(
            name,
            description,
            endpoint,
            node,
            skill_id,
            skill_description,
        )
        all_card_routes.extend(card_routes)
        all_rpc_routes.extend(rpc_routes)

    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=all_card_routes,
        jsonrpc_routes=all_rpc_routes,
    )

    logger.info("Registered %s A2A agents", len(agents))
