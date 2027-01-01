from __future__ import annotations

from html import escape


def form_html(form: str, words: str) -> str:
    cls = "needs-scripts"
    return (
        f"<div class='{cls}'>{form}</div><noscript><style>.{cls}{{display:none}}</style>"
        f"<p class='muted'>{escape(words)}</p></noscript>"
    )
