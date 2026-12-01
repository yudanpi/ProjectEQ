import re

PATTERNS = [
    (r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)", "[手机号]"),
    (r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[邮箱]"),
    (r"(?<!\d)\d{17}[\dXx](?!\d)", "[证件号]"),
    (r"(?<!\d)(?:\d[ -]?){14,18}\d(?!\d)", "[长号码]"),
]


def redact(text):
    for pattern, replacement in PATTERNS:
        text = re.sub(pattern, replacement, text)
    return text
