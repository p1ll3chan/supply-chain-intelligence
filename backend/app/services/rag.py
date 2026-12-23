import logging
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session

from app.models.supplier import Supplier
from app.models.score import SupplierScore
from app.models.document import Document, DocumentChunk
from app.services.embedding import EmbeddingProvider
from app.services.vector_search import search_similar_chunks
from app.services.web_search import WebSearchProvider
from app.core.config import get_settings

logger = logging.getLogger(__name__)


class LLMProvider(ABC):
    """Abstract base class for LLM providers."""

    @abstractmethod
    def generate_response(self, prompt: str) -> str:
        """Generate a response from the LLM."""
        pass


class MockLLMProvider(LLMProvider):
    """
    Mock LLM provider for testing.
    Returns structured responses based on input context.
    """

    def generate_response(self, prompt: str) -> str:
        if "NO EXTERNAL INTELLIGENCE AVAILABLE" in prompt:
            return (
                "**Quantitative Score Summary:** Based on the provided metrics, "
                "the supplier shows a competitive position in the market.\n\n"
                "**Relevant External Intelligence:** "
                "NO EXTERNAL INTELLIGENCE AVAILABLE\n\n"
                "**Identified Risks:** "
                "No external data available to assess risks.\n\n"
                "**Potential Advantages:** "
                "No external data available to identify advantages.\n\n"
                "**Limitations:** "
                "No documents available for analysis.\n\n"
                "**Recommendation:** "
                "Unable to provide a complete recommendation without external intelligence."
            )

        if "risks" in prompt.lower() or "risk" in prompt.lower():
            return (
                "**Quantitative Score Summary:** Based on the provided metrics, "
                "the supplier shows a competitive position in the market.\n\n"
                "**Relevant External Intelligence:** "
                "The supplier has been mentioned in recent industry reports.\n\n"
                "**Identified Risks:** "
                "FACT: Lead time is above average. "
                "INTERPRETATION: This may indicate supply chain vulnerabilities.\n\n"
                "**Potential Advantages:** "
                "FACT: High quality score. "
                "INTERPRETATION: Strong quality control processes.\n\n"
                "**Limitations:** "
                "Limited historical data available for long-term analysis.\n\n"
                "**Recommendation:** "
                "Based on the combined quantitative and qualitative analysis, "
                "this supplier presents a viable option with manageable risks."
            )
        return "Analysis completed based on provided data."


class OpenAILLMProvider(LLMProvider):
    """
    Real LLM provider using OpenAI's GPT-4o-mini model.
    Generates intelligent supplier intelligence reports.
    """

    def __init__(self, client=None, model: Optional[str] = None):
        """Defaults to OpenAI; pass an OpenAI-compatible client (e.g. OpenRouter) and model."""
        if client is None:
            settings = get_settings()
            if not settings.OPENAI_API_KEY:
                raise ValueError("OPENAI_API_KEY is required for OpenAI LLM")
            import openai
            client, model = openai.OpenAI(api_key=settings.OPENAI_API_KEY), settings.OPENAI_MODEL
        self._client = client
        self._model = model
        self.model_label = model

    def generate_response(self, prompt: str) -> str:
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": (
                    "You are a supply chain intelligence analyst. "
                    "Analyze supplier data and provide actionable insights. "
                    "Always distinguish FACT (from data) from INTERPRETATION (your analysis). "
                    "Be specific and cite sources when available.\n\n"
                    # The app renders exactly this subset; tables and # headings show as raw text
                    "Format rules: start each section with a line like **Quantitative Score Summary:** "
                    "and put its points on lines starting with '- '. Start a line or bullet with "
                    "'FACT: ' or 'INTERPRETATION: ' to label it. Use **bold** for emphasis. "
                    "Do not use tables, '#' headings, code blocks or horizontal rules. Keep it under 400 words."
                )},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            max_tokens=1500,
        )
        from app.services.ai_client import record_tokens
        record_tokens(self, response)
        return response.choices[0].message.content


class ClaudeLLMProvider(LLMProvider):
    """Supplier intelligence reports from Claude. Credentials come from ANTHROPIC_API_KEY or `ant auth login`."""

    SYSTEM = ("You are a supply chain intelligence analyst for Indian manufacturers. "
              "Analyze supplier data and provide actionable insights. "
              "Always distinguish FACT (from data) from INTERPRETATION (your analysis). "
              "Be specific and cite sources when available.")

    def __init__(self, client=None):
        import anthropic
        self._client = client or anthropic.Anthropic()
        self._model = get_settings().ANTHROPIC_MODEL

    def generate_response(self, prompt: str) -> str:
        response = self._client.beta.messages.create(
            model=self._model,
            max_tokens=16000,
            system=self.SYSTEM,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # retry on a fallback model if a safety classifier declines
            messages=[{"role": "user", "content": prompt}],
        )
        if response.stop_reason == "refusal":
            return "The model declined to produce this report."
        return "".join(b.text for b in response.content if b.type == "text")


def get_llm_provider(model: Optional[str] = None) -> LLMProvider:
    """
    Factory function: returns OpenAI provider if API key is set, else mock.
    """
    settings = get_settings()
    if settings.LLM_PROVIDER == "anthropic":
        try:
            return ClaudeLLMProvider()
        except Exception:
            return MockLLMProvider()
    if settings.LLM_PROVIDER in ("auto", "openrouter"):
        from app.services.ai_client import openrouter_client
        routed = openrouter_client("report", model)
        if routed:
            return OpenAILLMProvider(*routed)
        return MockLLMProvider()
    if settings.LLM_PROVIDER == "openai" and settings.OPENAI_API_KEY:
        try:
            return OpenAILLMProvider()
        except Exception:
            return MockLLMProvider()
    return MockLLMProvider()


def _describe_failure(error: Exception) -> str:
    """Short, user-safe reason for an outside-service failure (no raw API payloads)."""
    status = getattr(error, "status_code", None)
    detail = str(getattr(error, "body", "") or "").lower()
    if status == 429 and ("quota" in detail or "credit" in detail):
        return "provider account is out of credits"
    if status == 429:
        return "provider rate limit reached"
    if status in (401, 403):
        return "provider rejected the API key"
    if status is not None and status >= 500:
        return "provider is having an outage"
    if isinstance(error, (TimeoutError, ConnectionError)) or "Connection" in type(error).__name__ or "Timeout" in type(error).__name__:
        return "could not reach the provider"
    return "provider error"


def build_offline_report(
    supplier_context: Dict[str, Any],
    retrieved_chunks: List[Dict[str, Any]],
    web_results: List[Dict[str, Any]],
) -> str:
    """Report built only from data we hold, used when no AI model is available.

    Every FACT line comes from the supplier's own scores or source titles; the
    only INTERPRETATION is the fixed score-band rule in the recommendation.
    Unlike MockLLMProvider it never invents outside facts.
    """
    name = supplier_context.get("supplier_name", "This supplier")
    final = supplier_context.get("final_score")
    scores: Dict[str, float] = supplier_context.get("normalized_scores") or {}

    def label(metric: str) -> str:
        return metric.replace("_", " ")

    lines = ["**Quantitative Score Summary:**"]
    if final is None:
        lines.append(f"FACT: No score has been calculated for {name} yet.")
    else:
        lines.append(f"FACT: {name} has a final score of {final:.2f}/100.")
        for metric, value in sorted(scores.items(), key=lambda kv: -kv[1]):
            lines.append(f"- {label(metric)}: {value:.2f}")

    lines.append("\n**Relevant External Intelligence:**")
    titles = [c.get("document_title") for c in retrieved_chunks] + [w.get("title") for w in web_results]
    titles = [t for t in titles if t]
    if titles:
        lines.append("FACT: Related sources found, not analysed: " + "; ".join(titles))
    else:
        lines.append("None available.")

    # Score-based strengths and weaknesses (scores are 0-100, higher is better)
    strong = sorted((m for m in scores if scores[m] >= 90), key=lambda m: -scores[m])
    weak = sorted((m for m in scores if scores[m] < 60), key=lambda m: scores[m])

    lines.append("\n**Identified Risks:**")
    if weak:
        lines.append("FACT: Scored below 60: " + ", ".join(f"{label(m)} ({scores[m]:.2f})" for m in weak) + ".")
    elif scores:
        lowest = min(scores, key=scores.get)
        lines.append(f"FACT: No metric below 60. Lowest is {label(lowest)} ({scores[lowest]:.2f}).")
    else:
        lines.append("No scores yet, so no score-based risks can be shown.")

    lines.append("\n**Potential Advantages:**")
    if strong:
        lines.append("FACT: Scored 90 or above: " + ", ".join(f"{label(m)} ({scores[m]:.2f})" for m in strong) + ".")
    elif scores:
        highest = max(scores, key=scores.get)
        lines.append(f"FACT: No metric at 90 or above. Highest is {label(highest)} ({scores[highest]:.2f}).")
    else:
        lines.append("No scores yet, so no score-based advantages can be shown.")

    lines.append("\n**Limitations:**")
    lines.append("No AI analysis was run, so this summary covers scores only "
                 "and does not read documents or news.")

    lines.append("\n**Recommendation:**")
    if final is None:
        lines.append("INTERPRETATION: Score this supplier before deciding.")
    elif final >= 80:
        lines.append("INTERPRETATION: Strong on the scored metrics; worth shortlisting.")
    elif final >= 60:
        lines.append("INTERPRETATION: Acceptable on the scored metrics; check the risks above first.")
    else:
        lines.append("INTERPRETATION: Weak on the scored metrics; compare alternatives before ordering.")
    return "\n".join(lines)


def get_supplier_context(
    db: Session,
    supplier_id: int,
) -> Dict[str, Any]:
    """
    Gather quantitative context about a supplier.
    """
    supplier = db.query(Supplier).filter(Supplier.id == supplier_id).first()
    if not supplier:
        return {}

    latest_score = (
        db.query(SupplierScore)
        .filter(SupplierScore.supplier_id == supplier_id)
        .order_by(SupplierScore.calculated_at.desc())
        .first()
    )

    doc_count = db.query(Document).filter(Document.supplier_id == supplier_id).count()

    context = {
        "supplier_id": supplier.id,
        "supplier_name": supplier.supplier_name,
        "location": supplier.location,
        "website": supplier.website,
        "document_count": doc_count,
    }

    if latest_score:
        context["final_score"] = latest_score.final_score
        context["normalized_scores"] = latest_score.normalized_scores

    return context


def build_rag_prompt(
    query: str,
    supplier_context: Dict[str, Any],
    retrieved_chunks: List[Dict[str, Any]],
    web_results: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """
    Build a structured prompt for the LLM combining all context.
    """
    prompt_parts = []

    # Add supplier quantitative data
    prompt_parts.append("=== SUPPLIER QUANTITATIVE DATA ===")
    prompt_parts.append(f"Supplier: {supplier_context.get('supplier_name', 'Unknown')}")
    prompt_parts.append(f"Location: {supplier_context.get('location', 'Unknown')}")
    prompt_parts.append(f"Website: {supplier_context.get('website', 'Unknown')}")

    if "final_score" in supplier_context:
        prompt_parts.append(f"Final Score: {supplier_context['final_score']:.2f}/100")
        normalized = supplier_context.get("normalized_scores", {})
        if normalized:
            prompt_parts.append("Normalized Scores:")
            for metric, score in normalized.items():
                prompt_parts.append(f"  - {metric}: {score:.2f}")

    # Add retrieved local document chunks
    if retrieved_chunks:
        prompt_parts.append("\n=== RELEVANT INTERNAL DOCUMENTS ===")
        for i, chunk in enumerate(retrieved_chunks[:3], 1):
            prompt_parts.append(f"\n[Source {i}: {chunk.get('document_title', 'Unknown')} "
                              f"(Type: {chunk.get('source_type', 'unknown')})]")
            prompt_parts.append(chunk.get("content", ""))

    # Add web search results
    if web_results:
        prompt_parts.append("\n=== LIVE WEB INTELLIGENCE ===")
        for i, result in enumerate(web_results[:5], 1):
            prompt_parts.append(f"\n[Web Source {i}: {result.get('title', 'Unknown')}]")
            prompt_parts.append(f"URL: {result.get('url', 'N/A')}")
            prompt_parts.append(result.get("content", ""))

    if not retrieved_chunks and not web_results:
        prompt_parts.append("\n=== NO EXTERNAL INTELLIGENCE AVAILABLE ===")
        prompt_parts.append("No relevant documents or web results found for this query.")

    # Add user query
    prompt_parts.append(f"\n=== USER QUERY ===\n{query}")

    # Add output instructions
    prompt_parts.append("\n=== OUTPUT INSTRUCTIONS ===")
    prompt_parts.append("Generate a supplier intelligence report with these sections:")
    prompt_parts.append("1. Quantitative Score Summary")
    prompt_parts.append("2. Relevant External Intelligence (combine internal docs and web results)")
    prompt_parts.append("3. Identified Risks")
    prompt_parts.append("4. Potential Advantages")
    prompt_parts.append("5. Limitations")
    prompt_parts.append("6. Recommendation")
    prompt_parts.append("\nClearly distinguish FACT (from data) from INTERPRETATION (model analysis).")
    prompt_parts.append("When citing web sources, include the source URL.")

    return "\n".join(prompt_parts)


def generate_supplier_intelligence(
    db: Session,
    supplier_id: int,
    query: str,
    embedding_provider: EmbeddingProvider,
    llm_provider: LLMProvider,
    web_search_provider: Optional[WebSearchProvider] = None,
    top_k: int = 5,
) -> Dict[str, Any]:
    """
    Generate a supplier intelligence report combining RAG, quantitative data, and web search.
    """
    # Get supplier context
    supplier_context = get_supplier_context(db, supplier_id)
    if not supplier_context:
        raise ValueError(f"Supplier {supplier_id} not found.")

    # Each outside service (embeddings, web search, LLM) can fail on its own:
    # no credits, rate limits, network. A failure degrades the report and adds
    # a notice instead of failing the whole request.
    notices: List[str] = []

    # Retrieve relevant local documents
    try:
        retrieved_chunks = search_similar_chunks(
            db=db,
            query=query,
            embedding_provider=embedding_provider,
            supplier_id=supplier_id,
            top_k=top_k,
        )
    except Exception as e:
        logger.warning("RAG document search failed: %r", e)
        retrieved_chunks = []
        notices.append(f"Document search unavailable ({_describe_failure(e)}).")

    # Perform web search if provider is available
    web_results = []
    web_sources = []
    if web_search_provider:
        supplier_name = supplier_context.get("supplier_name", "")
        search_query = f"{supplier_name} {query}"
        try:
            web_results = web_search_provider.search(search_query, max_results=5)
        except Exception as e:
            logger.warning("RAG web search failed: %r", e)
            web_results = []
            notices.append(f"Web search unavailable ({_describe_failure(e)}).")
        for r in web_results:
            web_sources.append({
                "url": r.get("url", ""),
                "title": r.get("title", ""),
                "snippet": r.get("content", "")[:200],
            })

    # Build prompt with all context
    prompt = build_rag_prompt(query, supplier_context, retrieved_chunks, web_results)

    # Generate response. MockLLMProvider means no AI model is configured (the
    # same rule as ai_providers.llm_is_real); its canned text would read as real
    # analysis, so build the report from the supplier's own scores instead.
    generated_by = None  # model that wrote the report; None = offline summary from scores
    if isinstance(llm_provider, MockLLMProvider):
        notices.append(
            "AI analysis is not configured. "
            "Showing a summary built from the supplier's scores."
        )
        response = build_offline_report(supplier_context, retrieved_chunks, web_results)
    else:
        try:
            response = llm_provider.generate_response(prompt)
            generated_by = getattr(llm_provider, "model_label", None) or type(llm_provider).__name__
        except Exception as e:
            logger.warning("RAG LLM call failed: %r", e)
            notices.append(
                f"AI analysis unavailable ({_describe_failure(e)}). "
                "Showing an offline summary built from the supplier's scores."
            )
            response = build_offline_report(supplier_context, retrieved_chunks, web_results)

    # Build sources list from local docs
    sources = []
    seen_docs = set()
    for chunk in retrieved_chunks:
        doc_id = chunk.get("document_id")
        if doc_id and doc_id not in seen_docs:
            sources.append({
                "document_id": doc_id,
                "title": chunk.get("document_title"),
                "source_type": chunk.get("source_type"),
            })
            seen_docs.add(doc_id)

    # Add web sources
    for ws in web_sources:
        sources.append({
            "document_id": None,
            "title": ws["title"],
            "source_type": "web_search",
            "url": ws["url"],
        })

    return {
        "supplier_id": supplier_id,
        "supplier_name": supplier_context.get("supplier_name"),
        "final_score": supplier_context.get("final_score"),
        "normalized_scores": supplier_context.get("normalized_scores"),
        "retrieved_chunks_count": len(retrieved_chunks),
        "report": response,
        "sources": sources,
        "web_sources": web_sources,
        "notices": notices,
        "generated_by": generated_by,
    }
