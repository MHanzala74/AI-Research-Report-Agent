
"""
LangGraph pipeline: researcher -> synthesizer -> report_builder.
Agent-to-agent communication uses A2A JSON-RPC through Temps Agent Gateway.
"""

import json
import urllib.request
import urllib.error
import uuid

from langgraph.graph import StateGraph

from app.agents.state import AgentState
from app.utils.logger import logger
from app.utils.exception import AgentException
from app.core.config import settings


def _call_agent_gateway(agent_name: str, state: AgentState) -> AgentState:
    """Send an A2A SendMessage request through Temps Agent Gateway."""

    gateway_url = settings.ai_gateway_base_url.rstrip("/")

    # The LLM URL ends in /v1; A2A routes use the Gateway root.
    if gateway_url.endswith("/v1"):
        gateway_url = gateway_url[:-3]

    url = f"{gateway_url}/api/v1/internal/agents/{agent_name}"

    rpc_id = str(uuid.uuid4())
    message_id = str(uuid.uuid4())

    payload = {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": message_id,
                "role": "ROLE_USER",
                "parts": [
                    {
                        "data": dict(state),
                    }
                ],
            }
        },
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {settings.ai_gateway_api_key}",
            "A2A-Version": "1.0",
        },
        method="POST",
    )

    logger.info("A2A SendMessage to Gateway | agent=%s", agent_name)

    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            rpc_response = json.loads(
                response.read().decode("utf-8")
            )

        # JSON-RPC errors can also arrive with HTTP 200.
        if "error" in rpc_response:
            raise RuntimeError(
                f"A2A RPC error: {rpc_response['error']}"
            )

        result = rpc_response.get("result", {})
        task = result.get("task", result)

        if not isinstance(task, dict):
            raise RuntimeError("Invalid A2A response: task not found")

        task_status = task.get("status", {})
        task_state = task_status.get("state")

        if task_state == "TASK_STATE_FAILED":
            raise RuntimeError(
                f"A2A agent execution failed: {task_status}"
            )

        # Extract the agent's JSON result from its task artifact.
        for artifact in task.get("artifacts", []):
            for part in artifact.get("parts", []):
                data = part.get("data")

                if isinstance(data, dict):
                    logger.info(
                        "A2A response from Gateway | agent=%s state=%s",
                        agent_name,
                        task_state,
                    )
                    return data

        raise RuntimeError(
            f"No JSON data artifact returned by agent: {agent_name}"
        )

    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")

        logger.error(
            "A2A Gateway HTTP error | agent=%s status=%s detail=%s",
            agent_name,
            exc.code,
            detail,
        )

        raise AgentException(
            RuntimeError(f"Gateway HTTP error {exc.code}: {detail}")
        )

    except Exception as exc:
        logger.error(
            "A2A Gateway call failed | agent=%s error=%s",
            agent_name,
            exc,
        )
        raise AgentException(exc)


def researcher_http_node(state: AgentState) -> AgentState:
    return _call_agent_gateway("researcher", state)


def synthesizer_http_node(state: AgentState) -> AgentState:
    return _call_agent_gateway("synthesizer", state)


def report_builder_http_node(state: AgentState) -> AgentState:
    return _call_agent_gateway("report-builder", state)


def build_graph():
    logger.info("Building LangGraph pipeline...")

    try:
        g = StateGraph(AgentState)

        g.add_node("researcher", researcher_http_node)
        g.add_node("synthesizer", synthesizer_http_node)
        g.add_node("report_builder", report_builder_http_node)

        g.set_entry_point("researcher")
        g.add_edge("researcher", "synthesizer")
        g.add_edge("synthesizer", "report_builder")
        g.set_finish_point("report_builder")

        logger.info("Pipeline built with A2A Gateway routing")

        return g.compile()

    except Exception as exc:
        raise AgentException(exc)


def run_agent(query: str) -> dict:
    """Run the complete pipeline through A2A Agent Gateway."""

    logger.info("Agent run started | query=%s", query)

    try:
        pipeline = build_graph()

        state = {
            "query": query,
            "search_results": [],
            "summary": "",
            "final_report": "",
            "sources": [],
        }

        result = pipeline.invoke(state)

        logger.info("Agent run completed")

        return {
            "final_report": result.get("final_report", ""),
            "summary": result.get("summary", ""),
            "sources": result.get("sources", []),
        }

    except Exception as exc:
        raise AgentException(exc)
