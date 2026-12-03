
"""Internal HTTP endpoints for LangGraph agent nodes."""
import hmac
from typing import Any

from fastapi import APIRouter, Header, HTTPException

from app.core.config import settings
from app.agents.researcher import researcher_node
from app.agents.synthesizer import synthesizer_node
from app.agents.report_builder import report_builder_node
from app.utils.logger import logger

router = APIRouter(
    prefix="/internal/agents",
    tags=["Internal Agents"],
)


def _authorize(authorization: str | None) -> None:
    expected = settings.ai_gateway_api_key

    if not expected or not authorization:
        raise HTTPException(status_code=401, detail="Unauthorized")

    scheme, _, token = authorization.partition(" ")

    if (
        scheme.lower() != "bearer"
        or not hmac.compare_digest(token.strip(), expected)
    ):
        raise HTTPException(status_code=401, detail="Unauthorized")


@router.post("/researcher")
def run_researcher(
    state: dict[str, Any],
    authorization: str | None = Header(default=None),
):
    _authorize(authorization)
    logger.info("HTTP agent call received: Researcher")
    return researcher_node(state)


@router.post("/synthesizer")
def run_synthesizer(
    state: dict[str, Any],
    authorization: str | None = Header(default=None),
):
    _authorize(authorization)
    logger.info("HTTP agent call received: Synthesizer")
    return synthesizer_node(state)


@router.post("/report-builder")
def run_report_builder(
    state: dict[str, Any],
    authorization: str | None = Header(default=None),
):
    _authorize(authorization)
    logger.info("HTTP agent call received: Report Builder")
    return report_builder_node(state)
