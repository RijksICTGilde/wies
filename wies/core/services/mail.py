"""Mail from Wies, through ZAD's relay; a mail that fails never undoes what it reports on."""

import logging
import smtplib

import requests
from django.conf import settings
from django.core.mail import EmailMessage

from wies.core.services.mattermost import send_ops_message

logger = logging.getLogger(__name__)


def send(to: str, subject: str, body: str) -> bool:
    """False when the relay refused the mail; the ops channel hears about it."""
    message = EmailMessage(subject, body, to=[to], reply_to=[settings.EMAIL_REPLY_TO])
    try:
        message.send()
    except (smtplib.SMTPException, OSError) as exc:
        # TRY400 (logging.exception in except) suppressed: no traceback, as
        # SMTPRecipientsRefused carries the address; only the type is logged.
        logger.error("Could not send a mail: %s", type(exc).__name__)  # noqa: TRY400
        try:
            send_ops_message(
                f"Een e-mail van Wies kon niet worden verstuurd ({type(exc).__name__}). "
                "Controleer de mailinstellingen van Wies."
            )
        except requests.RequestException, ValueError:
            # ValueError: a malformed channel URL, which must not become a 500.
            logger.warning("Could not post to Mattermost", exc_info=True)
        return False
    return True
