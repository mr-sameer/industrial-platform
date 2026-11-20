"""
ARQ Worker settings for acquisition jobs.
"""

from arq.connections import RedisSettings
from app.core.config import get_settings

settings = get_settings()


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    queue_name = "arq:queue:acquisition"
    functions = ["execute_acquisition_job"]
    cron_jobs = []
    max_jobs = 10
    job_timeout = 300  # 5 minutes
    keep_result = 3600  # 1 hour