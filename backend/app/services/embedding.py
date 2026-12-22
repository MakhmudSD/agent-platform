"""Query/document embeddings through the same bounded provider transport."""
import google.generativeai as genai
from google.api_core.exceptions import GoogleAPIError

from app.core.config import get_settings
from app.core.run_limits import RunStopped
from app.core.run_trace import trace_step
from app.services.llm import _ensure_configured, PROVIDER_AUTH_ERRORS, provider_authorization_error
from app.services.provider_retry import TRANSIENT, retry_transient

_EMBEDDING_DIM = 1536


def embed_text(text: str) -> list[float]:
    settings = get_settings()
    _ensure_configured()

    def request():
        with trace_step("embedding", settings.embedding_model, arguments={"text": text}) as step:
            response = genai.embed_content(
                model=settings.embedding_model, content=text.replace("\n", " "), output_dimensionality=_EMBEDDING_DIM,
                request_options={"timeout": settings.provider_timeout_seconds, "retry": None},
            )
            vector = response["embedding"]
            step["result"] = {"dimensions": len(vector)}
            return vector

    try:
        return retry_transient(request)
    except PROVIDER_AUTH_ERRORS as error:
        raise provider_authorization_error(error) from None
    except (*TRANSIENT, GoogleAPIError):
        raise RunStopped("Policy search is unavailable because its embedding provider did not respond.") from None
