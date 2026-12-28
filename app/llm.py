"""The only place that knows which LLM provider is in use."""
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from . import config


def chat_model() -> BaseChatModel:
    if not config.API_KEY:
        raise SystemExit(f"{config.API_KEY_NAME} is empty. Add it to .env, then start again.")
    options = {"model": config.LLM_MODEL, "api_key": config.API_KEY, "base_url": config.LLM_BASE_URL,
               "timeout": 60}
    if config.LLM_REASONING_EFFORT != "default":
        options["reasoning_effort"] = config.LLM_REASONING_EFFORT
    if config.LLM_PROVIDER == "google":
        # The native client is needed: Gemini 3 wants its thought signatures sent back with
        # each tool call, and ChatOpenAI drops them. Retries ride out free-tier rate limits.
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(max_retries=5, **options)
    from langchain_openai import ChatOpenAI
    return ChatOpenAI(max_retries=3, use_responses_api=False, **options)


def embedding_model() -> Embeddings:
    if config.LLM_PROVIDER == "google":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        return GoogleGenerativeAIEmbeddings(model=config.EMBEDDING_MODEL, api_key=config.API_KEY,
                                            base_url=config.LLM_BASE_URL)
    from langchain_openai import OpenAIEmbeddings
    return OpenAIEmbeddings(model=config.EMBEDDING_MODEL, api_key=config.API_KEY,
                            base_url=config.LLM_BASE_URL, check_embedding_ctx_length=False)
