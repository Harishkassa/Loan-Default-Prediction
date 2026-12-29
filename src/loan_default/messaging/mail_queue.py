"""Send emails in a separate process, so a slow mail server keeps no customer waiting.

Start the worker in a second terminal:

    celery -A loan_default.messaging.mail_queue worker -l info

The API puts an email in Redis, the worker sends it and tries again if that fails. Without a
running worker the API sends the email itself, so no email waits for a worker that never comes.
"""
import logging
import os
import smtplib
from threading import Thread
from time import sleep

from celery import Celery
from celery.signals import worker_ready
from kombu.exceptions import OperationalError
from redis import Redis, RedisError

from loan_default.messaging.mail import SendMail, mail_sender
from loan_default.messaging.redis_connection import make_redis, redis_url

# Seconds before the next try. All tries end within about a minute: after that the customer can ask
# for a new code, and an older email arriving later would only confuse.
WAITS = (5, 10, 20)
WORKER_SIGN = "email-worker"  # this key exists while a worker is running
SIGN_LASTS = 15  # seconds

_log = logging.getLogger(__name__)

celery = Celery("loan_default")


@celery.add_defaults
def _settings() -> dict:
    """Read at the first use, so importing this file needs no .env."""
    return {
        "broker_url": redis_url(),
        "broker_transport_options": {"socket_connect_timeout": 2},
        "broker_connection_retry_on_startup": True,
        "task_default_queue": "emails",
        "task_ignore_result": True,
        "worker_enable_remote_control": False,
        # Celery's normal way of starting helper processes does not work on Windows.
        "worker_pool": "solo" if os.name == "nt" else "prefork",
        "worker_concurrency": 2,
    }


@celery.task(bind=True, max_retries=len(WAITS))
def send_email(self, to: str, subject: str, text: str) -> None:
    """Only the kind of error is logged: the full error can contain the address."""
    send = mail_sender()
    if send is None:
        _log.error("An email could not be sent: SMTP_HOST is not set in .env")
        return
    try:
        send(to, subject, text)
        return
    except (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused) as error:
        _log.error("An email could not be sent: %s", type(error).__name__)
        return  # the next try would fail the same way
    except (OSError, smtplib.SMTPException) as error:
        problem = type(error).__name__
    tries = self.request.retries
    if tries == len(WAITS):
        _log.error("An email could not be sent after %s tries: %s", tries + 1, problem)
        return
    _log.warning("An email could not be sent (%s). Next try in %s s", problem, WAITS[tries])
    raise self.retry(countdown=WAITS[tries])


def queued(send_now: SendMail | None, redis: Redis | None) -> SendMail | None:
    """Like send_now, but through the worker if one is running."""
    if send_now is None or redis is None:
        return send_now

    def send(to: str, subject: str, text: str) -> None:
        try:
            if redis.exists(WORKER_SIGN):
                send_email.apply_async((to, subject, text), retry=False, argsrepr="(hidden)")
                return
            _log.warning("No email worker is running, so the email is sent directly")
        except (RedisError, OperationalError) as error:
            _log.warning("Redis can't be used (%s), so the email is sent directly", type(error).__name__)
        send_now(to, subject, text)

    return send


@worker_ready.connect
def _show_sign(**_) -> None:
    Thread(target=_renew_sign, args=(make_redis(),), daemon=True).start()


def _renew_sign(redis: Redis) -> None:
    """In its own thread, because sending one email can keep the worker busy for 20 seconds."""
    while True:
        try:
            redis.set(WORKER_SIGN, "1", ex=SIGN_LASTS)
        except RedisError:
            pass  # Celery itself reports this and connects again
        sleep(SIGN_LASTS / 3)
