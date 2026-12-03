"""
LLM Router — tries Temps AI Gateway first, then Groq and OpenAI.
"""

from app.llm.groq_provider import GroqProvider
from app.llm.openai_provider import OpenAIProvider, GatewayProvider
from app.core.config import settings
from app.utils.logger import logger
from app.utils.exception import AgentException


class LLMRouter:
    """Tries providers in order; raises AgentException if all fail."""

    def __init__(self):
        self._providers = []

        if settings.ai_gateway_base_url and settings.ai_gateway_api_key:
            self._providers.append(GatewayProvider())
            logger.info("Temps AI Gateway configured as primary LLM")
        else:
            logger.warning("Temps AI Gateway is not configured")

        self._providers.extend([
            GroqProvider(),
            OpenAIProvider(),
        ])

    def generate(self, prompt: str) -> str:
        last_error = None

        for provider in self._providers:
            try:
                logger.info("Trying LLM provider: %s", provider.name)
                return provider.generate(prompt)
            except Exception as e:
                logger.warning(
                    "Provider %s failed: %s — trying next",
                    provider.name,
                    e,
                )
                last_error = e

        raise AgentException(
            last_error or RuntimeError("All LLM providers failed")
        )


llm_router = LLMRouter()