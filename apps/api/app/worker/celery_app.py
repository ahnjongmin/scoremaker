from __future__ import annotations

from celery import Celery

from app.config import get_settings

_s = get_settings()

celery_app = Celery("scoremaker", broker=_s.redis_url, backend=None, include=["app.worker.tasks"])
celery_app.conf.update(
    task_default_queue="pipeline",
    # audio analysis needs the ML image (torch, demucs, ...): served by a dedicated worker on its own queue
    task_routes={"analysis.run": {"queue": "analysis"}},
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=30 * 60,
    task_time_limit=35 * 60,
    task_ignore_result=True,
    task_always_eager=_s.celery_eager,
    task_eager_propagates=False,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 40 * 60},
)
