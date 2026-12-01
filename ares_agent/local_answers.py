"""Resolve small requests with deterministic local data."""

import re
from datetime import datetime

from .efficiency import local_reply

_TIME = re.compile(
    r"(?:(?:hello|hi|hey)[\s,!.]+)?"
    r"(?:what(?:'s| is) the (?:current )?time|what time is it|current time)(?: now)?[?!.]*",
    re.I,
)


def cheap_reply(prompt):
    if _TIME.fullmatch(prompt.strip()):
        now = datetime.now().astimezone()
        return now.strftime("%H:%M:%S %Z").rstrip()
    return local_reply(prompt)
