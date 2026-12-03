"""Swappable async job dispatch adapter (FastAPI BackgroundTasks locally, Celery in Phase 9+)."""

from collections.abc import Callable
from typing import Any, Protocol

from fastapi import BackgroundTasks


class JobRunner(Protocol):
    """Minimal task dispatch interface decouples routes from Celery during local dev."""

    def enqueue(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """Schedule a callable for background execution."""
        ...


class BackgroundTaskJobRunner:
    """Runs jobs via FastAPI BackgroundTasks (or inline when no request context exists)."""

    def __init__(self, background_tasks: BackgroundTasks | None = None) -> None:
        self._background_tasks = background_tasks

    def enqueue(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        if self._background_tasks is not None:
            self._background_tasks.add_task(fn, *args, **kwargs)
        else:
            fn(*args, **kwargs)


def get_job_runner(background_tasks: BackgroundTasks) -> JobRunner:
    """Return active JobRunner based on configuration.

    Phase 9 switches to Celery dispatch when JOB_RUNNER=celery while local dev
    runs via FastAPI BackgroundTasks.
    """
    return BackgroundTaskJobRunner(background_tasks)
