"""Logging for the app and the command line, with personal details and keys masked.

Code logs resume and job ids only. The masks are a second line of defence, for errors whose text
comes from a library or a service.
"""

import logging
import re
from typing import Any

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"

EMAIL = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")
KEYS = re.compile(
    r"\bsb_(?:secret|publishable)_[\w-]+"
    r"|\bgsk_\w+"
    r"|\beyJ[\w-]+(?:\.[\w-]+)+"  # a JSON web token
    r"|(?<=Bearer )\S+"
    # Any other long run of letters and digits. An id has dashes, so its runs are shorter.
    r"|\b(?=\w*\d)(?=\w*[A-Za-z])\w{32,}\b"
)
# The dashes on both sides are excluded, so that no part of an id looks like a phone number.
PHONE = re.compile(r"(?<![\w-])\+?\(?\d[\d ().-]{8,}\d(?![\w-])")
# Postgres quotes the values of a refused row, names included.
ROW_VALUES = re.compile(r"(Failing row contains |Key \([^)]*\)=)\(.*?\)(?=[.'\" ]|$)", re.DOTALL)


def mask(text: str) -> str:
    """Replace keys, emails, phone numbers and quoted database rows."""
    text = ROW_VALUES.sub(r"\1(***)", text)
    text = KEYS.sub("***", text)
    text = EMAIL.sub("***", text)
    return PHONE.sub(_mask_phone, text)


def _mask_phone(match: re.Match[str]) -> str:
    digits = sum(character.isdigit() for character in match[0])
    return "***" if 10 <= digits <= 15 else match[0]


def _masked_record(*args: Any, **kwargs: Any) -> logging.LogRecord:
    record = logging.LogRecord(*args, **kwargs)
    record.msg, record.args = mask(record.getMessage()), None
    if record.exc_info:
        # Formatters print this text instead of writing out the exception themselves.
        record.exc_text = mask(logging.Formatter().formatException(record.exc_info))
    return record


def setup_logging() -> None:
    """Log from level INFO to the terminal, masked. Calling it again changes nothing.

    Records are masked when they are made, because a filter on the root logger would miss
    Streamlit's own loggers, which report a crashed page.
    """
    logging.setLogRecordFactory(_masked_record)
    logging.basicConfig(format=FORMAT)
    # Not through basicConfig, which ignores the level if something else added a handler first.
    logging.getLogger().setLevel(logging.INFO)
    # At INFO, httpx logs every address, and those can hold user ids and signed links.
    logging.getLogger("httpx").setLevel(logging.WARNING)
