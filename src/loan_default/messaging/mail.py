"""Send a plain email through the account in .env.

Needs SMTP_HOST, SMTP_PORT, SMTP_USER and SMTP_PASSWORD. Without SMTP_HOST no email can be sent.
The connection is always encrypted.
"""
import smtplib
import ssl
from collections.abc import Callable
from email.message import EmailMessage
from pathlib import Path

from loan_default.errors import ConfigError
from loan_default.settings import ENV_FILE, read_settings

TIMEOUT_SECONDS = 20

# Called with: to, subject, text.
SendMail = Callable[[str, str, str], None]


def mail_sender(env_file: str | Path = ENV_FILE) -> SendMail | None:
    """A function that sends one email, or None if no mail account is set up."""
    try:
        host = read_settings("SMTP_HOST", env_file=env_file)["SMTP_HOST"]
    except ConfigError:
        return None
    values = read_settings("SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", env_file=env_file)
    if not values["SMTP_PORT"].isdigit():
        raise ConfigError("SMTP_PORT in .env must be a number")
    port, user, password = int(values["SMTP_PORT"]), values["SMTP_USER"], values["SMTP_PASSWORD"]

    def send(to: str, subject: str, text: str) -> None:
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = user, to, subject
        message.set_content(text)
        secure = ssl.create_default_context()
        if port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT_SECONDS, context=secure)
        else:
            server = smtplib.SMTP(host, port, timeout=TIMEOUT_SECONDS)
        with server:
            if port != 465:
                server.starttls(context=secure)
            server.login(user, password)
            server.send_message(message)

    return send
