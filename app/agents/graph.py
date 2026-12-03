
"""
LangGraph pipeline: researcher → synthesizer → report_builder.
Agent-to-agent calls are routed through Temps Agent Gateway over HTTP.
"""
import json
import urllib.request
import urllib.error

from langgraph.graph import StateGraph

from app.agents.state import AgentState
from app.utils.logger import logger
from app.utils.exception import AgentException
from app.core.config import settings


def _call_agent_gateway(agent_name: str, state: AgentState) -> AgentState:
    """Send agent state through Agent Gateway to an internal agent endpoint."""

    gateway_url = settings.ai_gateway_base_url.rstrip("/")

    # The existing LLM URL ends in /v1; HTTP agent routes use the Gateway root.
    if gateway_url.endswith("/v1"):
        gateway_url = gateway_url[:-3]

    url = f"{gateway_url}/api/v1/internal/agents/{agent_name}"

    payload = json.dumps(state).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {settings.ai_gateway_api_key}",
        },
        method="POST",
    )

    logger.info("Agent HTTP request → Gateway | agent=%s", agent_name)

    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            result = json.loads(response.read().decode("utf-8"))

        logger.info("Agent HTTP response ← Gateway | agent=%s", agent_name)
        return result

    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        logger.error(
            "Gateway HTTP error | agent=%s status=%s detail=%s",
            agent_name, exc.code, detail
        )
        raise AgentException(
            RuntimeError(f"Gateway HTTP error {exc.code}: {detail}")
        )

    except Exception as exc:
        logger.error("Gateway agent call failed | agent=%s error=%s", agent_name, exc)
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

        logger.info("Pipeline built with Agent Gateway HTTP routing")
        return g.compile()

    except Exception as exc:
        raise AgentException(exc)


def run_agent(query: str) -> dict:
    """Run the full pipeline through Agent Gateway HTTP routes."""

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
