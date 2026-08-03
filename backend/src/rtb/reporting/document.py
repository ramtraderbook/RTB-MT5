"""Assembling one self-contained report document.

Shared by every page (`backtest`, `grid`, and the optimization,
robustness and live-comparison pages that are planned), because all of
them face the same three problems and getting any of them wrong is
silent.

## 1. The payload must not be able to close its own `<script>`

Data travels in `<script type="application/json">`. An HTML parser ends
that element at the first literal `</script` in the TEXT, whatever the
JSON quoting says -- so a deal comment or a broker rejection reason
containing that sequence terminates the block early and spills the rest
of the payload into the document as markup. `embed_json()` escapes `<`,
`>` and `&` into `\\uXXXX`, which JSON reads as the identical characters
and HTML cannot see at all. The sequence becomes unrepresentable rather
than merely improbable.

## 2. CSS and JavaScript cannot go through `str.format()`

Both are full of literal braces. `"{--blue}"` is a valid `str.format`
field name, so a stylesheet passed through `format()` either raises or,
worse, silently substitutes. So a skeleton is formatted while it still
holds only its copy placeholders, and the brace-heavy blocks are
substituted afterwards by plain replacement, which has no syntax of its
own to collide with.

## 3. Copy is escaped once, here

Every label from `rtb.reporting.copy_es` is written into markup, and a
label containing `<` or `&` would otherwise inject. `escape_html()` is
the single place that happens.
"""

from __future__ import annotations

import json

__all__ = [
    "CSS_SLOT",
    "JS_SLOT",
    "PAYLOAD_SLOT",
    "embed_json",
    "escape_html",
    "inject_assets",
]

CSS_SLOT = "@@RTB_CSS@@"
JS_SLOT = "@@RTB_JS@@"
PAYLOAD_SLOT = "@@RTB_PAYLOAD@@"


def embed_json(payload: object) -> str:
    """Serialise `payload` so it cannot terminate its own `<script>`.

    `sort_keys` is on so output is stable across runs and processes:
    without it, dict iteration differences would make two identical
    reports produce different bytes, and every golden file would be
    fragile for no reason.

    `allow_nan` is OFF. Python's `json` writes `NaN` and `Infinity` by
    default, which are not valid JSON and which `JSON.parse` rejects --
    so a single non-finite value would leave the page blank with a
    console error nobody reads. Raising here instead points at the
    defect: this package's own contract is that an unmeasurable value is
    `None`, never a non-finite float.
    """
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def inject_assets(document: str, *, css: str, js: str, payload: str) -> str:
    """Substitute the three brace-heavy blocks into a formatted skeleton.

    The substitutions are CHAINED, so an earlier one could in principle
    plant a token a later one then expands -- a stylesheet containing the
    literal `PAYLOAD_SLOT` string would have the payload injected into
    it. That is checked rather than assumed: an earlier revision of this
    docstring claimed the replacements were independent, which was simply
    false, and the safety rested on the convention that nobody writes
    `@@RTB_PAYLOAD@@` into a CSS file.

    Refused rather than escaped, because a slot token appearing in an
    asset is never legitimate -- it means someone pasted generator
    machinery into a stylesheet.
    """
    for name, block in (("css", css), ("js", js)):
        for token in (CSS_SLOT, JS_SLOT, PAYLOAD_SLOT):
            if token in block:
                raise ValueError(
                    f"the {name} asset contains the substitution token {token!r}; a later "
                    "replacement in this chain would expand it and inject one block into "
                    "another"
                )
    return (
        document.replace(CSS_SLOT, css)
        .replace(JS_SLOT, js)
        .replace(PAYLOAD_SLOT, payload)
    )
