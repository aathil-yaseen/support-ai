"""Schedules periodic tasks (run exactly one instance).

taskiq scheduler supportai.worker.scheduler:scheduler supportai.worker.tasks
"""

from __future__ import annotations

from taskiq import TaskiqScheduler
from taskiq.schedule_sources import LabelScheduleSource

from supportai.worker.broker import broker

scheduler = TaskiqScheduler(broker=broker, sources=[LabelScheduleSource(broker)])
