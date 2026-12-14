import logging

from app.rabbitmq import rabbit_consumer

logger = logging.getLogger(__name__)
_listen_task = None


def log_consumer_result(task):
    if not task.cancelled() and task.exception():
        exc = task.exception()
        logger.error("rabbit.consumer_stopped", exc_info=(type(exc), exc, exc.__traceback__))


def start_background_tasks():
    global _listen_task
    loop = __import__('asyncio').get_running_loop()
    _listen_task = loop.create_task(rabbit_consumer())
    _listen_task.add_done_callback(log_consumer_result)


def stop_background_tasks():
    if _listen_task:
        _listen_task.cancel()
