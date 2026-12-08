"""Remove private details from message text before anything is saved to processed/.

Replaced with placeholders: links, emails, phone numbers, long digit strings
(card / account numbers), verification codes and street addresses. Order
matters: links and emails go first so their digits are not mistaken for phone
numbers.
"""
from __future__ import annotations

import re

URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
EMAIL = re.compile(r"(?i)\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
# Verification codes: a 4-8 digit number near a word like "code"/"verification".
CODE = re.compile(
    r"(?i)\b(code|verification|passcode|otp|pin)\b([^\d\n]{0,25})\d{4,8}\b"
)
PHONE = re.compile(
    r"(?<![\w$])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)"
)
LONG_NUMBER = re.compile(r"\b\d(?:[ -]?\d){11,}\b")  # 12+ digits: cards, accounts
# Street addresses. Two patterns, to avoid false alarms like "5 min on the way":
#  1. Capitalized street name + any suffix:   "1234 N Eddy Street", "12 Notre Dame Ave"
#  2. Any-case street name + short suffix:    "405 college ave", "18 main st"
_SUFFIX_LONG = (r"st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|ln|lane|way|ct|court|"
                r"pl|place|ter|terrace|cir|circle|pkwy|parkway|hwy|highway")
_UNIT = r"(?:,?\s*(?i:apt|unit|suite|#)\s*\w+)?"
STREET_CAP = re.compile(
    r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Z][\w'-]*\s+){1,3}(?i:" + _SUFFIX_LONG + r")\b\.?" + _UNIT
)
STREET_ABBR = re.compile(
    r"(?i)\b\d{1,6}\s+(?:[a-z][\w'-]*\s+){1,2}(?:st|ave|rd|blvd|ln|ct|pkwy)\b\.?" + _UNIT
)


def scrub(text: str) -> str:
    if not text:
        return text
    text = URL.sub("[link]", text)
    text = EMAIL.sub("[email]", text)
    text = CODE.sub(lambda m: f"{m.group(1)}{m.group(2)}[code]", text)
    text = LONG_NUMBER.sub("[number]", text)
    text = PHONE.sub("[phone]", text)
    text = STREET_CAP.sub("[address]", text)
    text = STREET_ABBR.sub("[address]", text)
    return text
