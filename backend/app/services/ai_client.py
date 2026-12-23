"""
One place that builds the OpenAI-compatible client for each AI job.

OpenRouter (when OPENROUTER_API_KEY is set) serves every job from one key, each with its
own model: supplier reports, the procurement agent, and document embeddings. Without it,
an OpenAI key is used where configured, and otherwise callers fall back to offline modes.
"""
from typing import Literal, Optional, Tuple

from app.core.config import get_settings

Purpose = Literal["report", "agent", "embedding"]

# A generic app name only: OpenRouter shows it on its usage page. Nothing about the user.
APP_TITLE = "Supply Chain Intelligence"


def openrouter_client(purpose: Purpose, model: Optional[str] = None) -> Optional[Tuple[object, str]]:
    """(client, model) for this job via OpenRouter, or None when no OpenRouter key is set.
    `model` overrides the platform default (an organization's choice, already allow-listed)."""
    s = get_settings()
    if not s.OPENROUTER_API_KEY:
        return None
    import openai
    client = openai.OpenAI(
        api_key=s.OPENROUTER_API_KEY,
        base_url=s.OPENROUTER_BASE_URL,
        default_headers={"X-Title": APP_TITLE},
        max_retries=3,      # free-tier keys are rate limited; the SDK backs off on 429/5xx
        timeout=90,
    )
    model = model or {"report": s.OPENROUTER_REPORT_MODEL, "agent": s.OPENROUTER_AGENT_MODEL,
                      "embedding": s.OPENROUTER_EMBEDDING_MODEL}[purpose]
    return client, model


def record_tokens(holder, response) -> None:
    """Add a response's token counts (when the provider reports them) to holder.tokens_in/out."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return
    holder.tokens_in = (getattr(holder, "tokens_in", 0) or 0) + (getattr(usage, "prompt_tokens", 0) or 0)
    holder.tokens_out = (getattr(holder, "tokens_out", 0) or 0) + (getattr(usage, "completion_tokens", 0) or 0)
