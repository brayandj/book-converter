import re

ACCENT_COLOR = "#456882"
ACCENT_RUN_COLOR = "456882"
OPEN_TOKEN = "\ue000"
CLOSE_TOKEN = "\ue001"
ADJACENT_SPANS = re.compile(CLOSE_TOKEN + r"(\s*)" + OPEN_TOKEN)


def render_accent_spans(markdown):
    merged = ADJACENT_SPANS.sub(r"\1", markdown)
    opened = merged.replace(OPEN_TOKEN, f'<span style="color:{ACCENT_COLOR}">')
    return opened.replace(CLOSE_TOKEN, "</span>")
