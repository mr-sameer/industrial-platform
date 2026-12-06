"""
ARQ Worker settings for acquisition jobs.
"""

from arq.connections import RedisSettings
from app.core.config import get_settings
from app.db.redis_client import prefix_redis_key

settings = get_settings()


def get_arq_queue_name() -> str:
    """Return the acquisition ARQ queue name namespaced by REDIS_KEY_PREFIX."""
    return prefix_redis_key("arq:queue:acquisition")


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    queue_name = get_arq_queue_name()
    functions = ["execute_acquisition_job"]
    cron_jobs = []
    max_jobs = 10
    job_timeout = 300  # 5 minutes
    keep_result = 3600  # 1 hour