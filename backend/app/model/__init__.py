"""
Local LLM integration (Phase 4B setup).

Loads a manually downloaded GGUF model (e.g. Qwen2.5-Coder 7B Instruct)
from ``backend/model/`` through LangChain's ``ChatLlamaCpp`` integration
(llama.cpp). This package is intentionally lazy: importing it never loads
a model and never requires the optional LangChain/llama-cpp packages to be
installed. The model is created only when ``get_chat_model()`` is called
explicitly by a future service, and is cached per configuration.

Configuration is read from ``LOCAL_LLM_*`` environment variables, falling
back to matching ``Settings`` attributes if they are added to
``app.core.config`` later, then to the defaults in ``config.py`` here.
"""

from app.model.config import LocalLLMConfig, load_config
from app.model.loader import (
    LocalLLMError,
    LocalLLMUnavailableError,
    get_chat_model,
    reset_chat_model,
    resolve_model_path,
)

__all__ = [
    "LocalLLMConfig",
    "LocalLLMError",
    "LocalLLMUnavailableError",
    "get_chat_model",
    "load_config",
    "reset_chat_model",
    "resolve_model_path",
]
