"""
APScheduler configuration and factory.
"""
from __future__ import annotations

import logging

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.schedulers.background import BackgroundScheduler

logger = logging.getLogger(__name__)


def create_scheduler() -> BackgroundScheduler:
    """Create and return a configured BackgroundScheduler (not yet started)."""
    scheduler = BackgroundScheduler(
        jobstores={"default": MemoryJobStore()},
        executors={"default": ThreadPoolExecutor(max_workers=5)},
        job_defaults={
            "coalesce": True,        # merge missed runs into one
            "max_instances": 1,      # don't pile up duplicate job instances
            "misfire_grace_time": 300,  # 5-minute grace for missed jobs
        },
    )
    return scheduler
