"""Swappable async job dispatch adapter (FastAPI BackgroundTasks locally, Celery in Phase 9+)."""

from collections.abc import Callable
from typing import Any, Protocol

from fastapi import BackgroundTasks

from productensure.core.config import get_settings


class JobRunner(Protocol):
    """Minimal task dispatch interface decoupling routes from Celery during local dev."""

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


class CeleryJobRunner:
    """Dispatches supported background jobs to Celery workers over Redis broker."""

    def enqueue(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        task_name = getattr(fn, "__name__", "")
        if task_name == "run_qr_generation_job":
            from productensure.workers.tasks import generate_qr_job_task

            job_id = args[0] if args else kwargs["job_id"]
            chunk_size = kwargs.get("chunk_size")
            if chunk_size is not None:
                generate_qr_job_task.delay(str(job_id), chunk_size=int(chunk_size))
            else:
                generate_qr_job_task.delay(str(job_id))
            return

        raise ValueError(f"Unsupported Celery task dispatch target: {fn!r}")


def get_job_runner(background_tasks: BackgroundTasks) -> JobRunner:
    """Return active JobRunner based on `JOB_RUNNER` setting (`background` or `celery`)."""
    if get_settings().job_runner == "celery":
        return CeleryJobRunner()
    return BackgroundTaskJobRunner(background_tasks)
