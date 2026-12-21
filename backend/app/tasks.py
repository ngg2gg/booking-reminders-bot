from celery import Celery

from .config import config
from .delivery import dispatch

celery = Celery("booking", broker=config().redis_url)
celery.conf.update(
    timezone="UTC",
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
    beat_schedule={"dispatch-due-booking-jobs": {"task": "booking.dispatch", "schedule": 15.0}},
)


@celery.task(name="booking.dispatch")
def dispatch_jobs():
    return dispatch()
