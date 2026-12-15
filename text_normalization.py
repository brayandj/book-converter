import html
import re

NON_ALPHANUMERIC = re.compile(r"[^0-9a-z]")


def normalize(text):
    return NON_ALPHANUMERIC.sub("", html.unescape(text).lower())
