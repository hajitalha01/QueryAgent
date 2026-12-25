"""
Lazy loader for the local GGUF model via LangChain ``ChatLlamaCpp``.

Nothing here runs at import time or application startup. ``get_chat_model``
resolves the GGUF file, imports LangChain/llama-cpp on first use, builds
one cached ``ChatLlamaCpp`` instance per configuration, and raises safe,
actionable errors when the model file or the optional packages are missing.
Error messages contain file basenames only -- never credentials or content.
"""

import contextvars
import logging
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from app.core.config import settings
from app.model.config import LocalLLMConfig, load_config

logger = logging.getLogger("queryagent.llm")

SHARD_RE = re.compile(r'^(.+)-(\d+)-of-(\d+)\.gguf$', re.IGNORECASE)


class LocalLLMError(RuntimeError):
    """Base class for safe local-LLM setup failures."""


class LocalLLMUnavailableError(LocalLLMError):
    """The model file or the LangChain/llama.cpp packages are unavailable."""


class LocalLLMInferenceBusyError(LocalLLMError):
    """The shared local-model capacity is currently busy."""

    def __init__(
        self,
        message: str = "The local model is busy. Please try again shortly.",
    ) -> None:
        super().__init__(message)


def resolve_model_path(config: LocalLLMConfig) -> Path:
    """
    Resolve the configured path to exactly one GGUF file.

    A file path is used as-is (must end in ``.gguf``). A directory path is
    scanned for ``*.gguf`` files: exactly one is selected; zero or several
    raise a clear error naming the files (basenames only) to choose from.
    """
    path = config.model_path

    if path.is_file():
        if path.suffix.lower() != ".gguf":
            raise LocalLLMUnavailableError(
                f"Configured model file '{path.name}' is not a .gguf file."
            )
        return path

    if path.is_dir():
        candidates = sorted(
            entry
            for entry in path.iterdir()
            if entry.is_file() and entry.suffix.lower() == ".gguf"
        )
        if len(candidates) == 1:
            c = candidates[0]
            m = SHARD_RE.match(c.name)
            if m and int(m.group(3)) > 1:
                # Single file matching split-shard pattern with total > 1:
                # incomplete shard set (only one shard present).
                names = ", ".join(entry.name for entry in candidates)
                raise LocalLLMUnavailableError(
                    f"Incomplete split GGUF shard set ({names}). "
                    f"Found shard {m.group(2)}-of-{m.group(3)} but shard set is "
                    "incomplete. Place all shards (1 through N) in the directory, "
                    "or set LOCAL_LLM_MODEL_PATH to a single .gguf file."
                )
            return c

        # ----- Split GGUF shard handling (2+ .gguf files) -----
        # All candidates must match the split-shard pattern:
        #   <basename>-<shard_num>-of-<total>.gguf
        shard_info = None  # (basename, shard_num, total_shards)
        for c in candidates:
            m = SHARD_RE.match(c.name)
            if not m:
                # At least one file is not a split shard → treat as unrelated .gguf files
                names = ", ".join(entry.name for entry in candidates)
                raise LocalLLMUnavailableError(
                    f"Multiple .gguf files found ({names}). Set "
                    "LOCAL_LLM_MODEL_PATH to the exact model file to use."
                )
            # First shard sets the reference basename/total-count
            if shard_info is None:
                shard_info = m
            else:
                # Verify identical basename prefix
                if m.group(1) != shard_info.group(1):
                    names = ", ".join(entry.name for entry in candidates)
                    raise LocalLLMUnavailableError(
                        f"Split GGUF shard basename mismatch ({names}). "
                        "All shards must belong to the same model."
                    )
                # Verify identical total shard count
                if m.group(3) != shard_info.group(3):
                    names = ", ".join(entry.name for entry in candidates)
                    raise LocalLLMUnavailableError(
                        f"Split GGUF shard count mismatch ({names}). "
                        "All shards must have the same total shard count."
                    )

        # At this point all candidates are split shards of the same model.
        # Verify shard numbers are exactly 1..N with no gaps or duplicates.
        shard_nums = sorted(int(m.group(2)) for m in (
            SHARD_RE.match(c.name) for c in candidates))  # type: ignore[arg-type]
        expected = list(range(1, int(shard_info.group(3)) + 1))
        if shard_nums != expected:
            names = ", ".join(entry.name for entry in candidates)
            raise LocalLLMUnavailableError(
                f"Split GGUF shard numbers mismatch ({names}). "
                f"Expected shards 1 through {shard_info.group(3)}, "
                f"but found {shard_nums[1] if len(shard_nums) > 1 else shard_nums[0]}"
                + (f" and {shard_nums[-1]}" if len(shard_nums) > 1 else ""),
            )

        # Return the first shard (lowest shard number) —
        # llama-cpp-python opens the full model from the first shard.
        first_shard = min(candidates, key=lambda c: int(SHARD_RE.match(c.name).group(2)))  # type: ignore[arg-type]
        return first_shard

    raise LocalLLMUnavailableError(
        f"Local LLM model path '{path.name}' does not exist. Place a .gguf "
        "file in backend/model/ or set LOCAL_LLM_MODEL_PATH."
    )


_LOCK = threading.Lock()
_CACHED_CONFIG: LocalLLMConfig | None = None
_CACHED_MODEL: Any | None = None


@dataclass(frozen=True)
class _InferenceSlot:
    semaphore: threading.BoundedSemaphore
    owner_thread_id: int


_INFERENCE_GATE_LOCK = threading.Lock()
_INFERENCE_SEMAPHORE: threading.BoundedSemaphore | None = None
_ACTIVE_INFERENCE_SLOT: contextvars.ContextVar[_InferenceSlot | None] = (
    contextvars.ContextVar("queryagent_active_inference_slot", default=None)
)


def _get_inference_semaphore() -> threading.BoundedSemaphore:
    global _INFERENCE_SEMAPHORE

    with _INFERENCE_GATE_LOCK:
        if _INFERENCE_SEMAPHORE is None:
            _INFERENCE_SEMAPHORE = threading.BoundedSemaphore(
                settings.LOCAL_LLM_MAX_CONCURRENCY
            )
        return _INFERENCE_SEMAPHORE


def reset_inference_gate() -> None:
    """Reset the shared inference gate (tests only; call when idle)."""
    global _INFERENCE_SEMAPHORE

    with _INFERENCE_GATE_LOCK:
        _INFERENCE_SEMAPHORE = None
    _ACTIVE_INFERENCE_SLOT.set(None)


@contextmanager
def local_llm_capacity_slot() -> Iterator[None]:
    """
    Reserve one shared local-model capacity slot for this execution context.

    Nested calls on the same thread reuse the outer slot so a route can hold
    one reservation across its turn and its services can invoke the model
    without acquiring a second permit. A direct service call acquires its own
    slot. The slot is always released on exit, including exceptions.
    """
    current_thread_id = threading.get_ident()
    current_slot = _ACTIVE_INFERENCE_SLOT.get()
    if (
        current_slot is not None
        and current_slot.owner_thread_id == current_thread_id
    ):
        yield
        return

    semaphore = _get_inference_semaphore()
    timeout = settings.LOCAL_LLM_INFERENCE_ACQUIRE_TIMEOUT_SECONDS
    if not semaphore.acquire(timeout=timeout):
        raise LocalLLMInferenceBusyError()

    slot = _InferenceSlot(
        semaphore=semaphore,
        owner_thread_id=current_thread_id,
    )
    token = _ACTIVE_INFERENCE_SLOT.set(slot)
    try:
        yield
    finally:
        _ACTIVE_INFERENCE_SLOT.reset(token)
        semaphore.release()


def reset_chat_model() -> None:
    """Drop the cached model instance (tests/future hot-reload only)."""
    global _CACHED_CONFIG, _CACHED_MODEL
    with _LOCK:
        _CACHED_CONFIG = None
        _CACHED_MODEL = None


def get_chat_model(config: LocalLLMConfig | None = None) -> Any:
    """
    Return a cached LangChain ``ChatLlamaCpp`` instance for ``config``
    (defaults from ``load_config()``), creating it on first use. Raises
    ``LocalLLMUnavailableError`` with a safe message if the GGUF file or
    the langchain-community / llama-cpp-python packages are missing.
    """
    global _CACHED_CONFIG, _CACHED_MODEL

    effective = config if config is not None else load_config()

    with _LOCK:
        if _CACHED_MODEL is not None and _CACHED_CONFIG == effective:
            return _CACHED_MODEL

        model_path = resolve_model_path(effective)

        try:
            from langchain_community.chat_models import ChatLlamaCpp
        except ImportError as exc:
            raise LocalLLMUnavailableError(
                "Local LLM packages are not installed. Install "
                "langchain-community and llama-cpp-python (see Phase 4B "
                "setup notes) before loading a local model."
            ) from exc

        logger.info(
            "Loading local LLM model %s (context=%s, threads=%s)",
            model_path.name,
            effective.context_window,
            effective.n_threads,
        )
        model = ChatLlamaCpp(
            model_path=str(model_path),
            n_ctx=effective.context_window,
            n_threads=effective.n_threads,
            temperature=effective.temperature,
            max_tokens=effective.max_tokens,
            verbose=False,
        )

        _CACHED_CONFIG = effective
        _CACHED_MODEL = model
        return model
