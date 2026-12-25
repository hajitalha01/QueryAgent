"""
Configuration for the local LLM integration.

Precedence: ``LOCAL_LLM_*`` environment variables, then matching
``app.core.config.Settings`` attributes (if/when they are added there),
then the defaults below. No specific GGUF filename is hardcoded: the
configured path defaults to the ``backend/model/`` directory and the
loader discovers the ``.gguf`` file inside it.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from app.core.config import BASE_DIR, settings

DEFAULT_MODEL_DIR = BASE_DIR / "model"


def _setting_or_default(env_name: str, settings_name: str, default):
    raw = os.environ.get(env_name)
    if raw is not None and str(raw).strip() != "":
        return raw
    value = getattr(settings, settings_name, None)
    return default if value is None else value


@dataclass(frozen=True)
class LocalLLMConfig:
    """Resolved local-LLM settings (paths may be a file or a directory)."""

    model_path: Path
    context_window: int = 4096
    temperature: float = 0.0
    max_tokens: int = 1024
    n_threads: int | None = None

    def __post_init__(self) -> None:
        if self.context_window < 512:
            raise ValueError("LOCAL_LLM_CONTEXT_WINDOW must be at least 512")
        if not 0.0 <= self.temperature <= 2.0:
            raise ValueError("LOCAL_LLM_TEMPERATURE must be between 0.0 and 2.0")
        if self.max_tokens < 1:
            raise ValueError("LOCAL_LLM_MAX_TOKENS must be at least 1")
        if self.n_threads is not None and self.n_threads < 1:
            raise ValueError("LOCAL_LLM_THREADS must be at least 1")


def _resolve_path(raw: str | Path) -> Path:
    path = Path(raw).expanduser()
    return path if path.is_absolute() else BASE_DIR / path


def load_config() -> LocalLLMConfig:
    threads_raw = _setting_or_default("LOCAL_LLM_THREADS", "LOCAL_LLM_THREADS", None)

    return LocalLLMConfig(
        model_path=_resolve_path(
            _setting_or_default(
                "LOCAL_LLM_MODEL_PATH", "LOCAL_LLM_MODEL_PATH", DEFAULT_MODEL_DIR
            )
        ),
        context_window=int(
            _setting_or_default(
                "LOCAL_LLM_CONTEXT_WINDOW", "LOCAL_LLM_CONTEXT_WINDOW", 4096
            )
        ),
        temperature=float(
            _setting_or_default(
                "LOCAL_LLM_TEMPERATURE", "LOCAL_LLM_TEMPERATURE", 0.0
            )
        ),
        max_tokens=int(
            _setting_or_default("LOCAL_LLM_MAX_TOKENS", "LOCAL_LLM_MAX_TOKENS", 1024)
        ),
        n_threads=(
            int(threads_raw)
            if threads_raw is not None and str(threads_raw).strip() != ""
            else None
        ),
    )
