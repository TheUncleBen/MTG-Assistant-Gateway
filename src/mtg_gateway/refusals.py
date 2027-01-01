from __future__ import annotations

WRITES_OFF = "Archidekt writes are switched off on this gateway, so nothing was sent to Archidekt."
WRITES_OFF_KEPT = WRITES_OFF + " The change stays waiting and can be applied once writes are switched on."
WRITES_OFF_KEPT_MANY = (
    WRITES_OFF + " The changes stay waiting and can be applied once writes are switched on."
)
WRITES_OFF_STATE = "Archidekt writes are switched off on this gateway"
FOLLOW_SELF = "You can't follow yourself on Archidekt."


def sentence(text: object) -> str:
    words = str(text).strip()
    if not words:
        return words
    words = (
        words[0].upper() + words[1:] if words[0].islower() and "_" not in words.split(" ", 1)[0] else words
    )
    return words if words[-1] in ".!?…" else words + "."


def could_not_change(failed: list[str], what: str = "changed") -> str:
    if not failed:
        return ""
    more = f"; and {len(failed) - 5} more" if len(failed) > 5 else ""
    return f" {len(failed)} could not be {what}: {'; '.join(failed[:5])}{more}."


def _account(public_url: str) -> str:
    return f"at {public_url.rstrip('/')}/account" if public_url else "on the Account page"


def not_linked(public_url: str = "") -> str:
    return f"No Archidekt account is linked. Link one {_account(public_url)}."


def relink(public_url: str = "") -> str:
    return (
        "Archidekt no longer accepts the stored session. Relink your Archidekt account "
        f"{_account(public_url)}."
    )


def no_user_id(public_url: str = "") -> str:
    return f"The linked Archidekt account is missing its user ID. Relink it {_account(public_url)}."


NOT_OWN_COMMENT = "Only your own comments can be changed or deleted."
OWN_COMMENT_VOTE = "You can't vote on your own comment."
EMPTY_COMMENT = "The comment is empty: write it first."
ARCHIVED_COMMENT = "That comment is archived on Archidekt, so it can't be voted on."


def comment_too_long(most: int) -> str:
    return f"A comment can be at most {most} characters."
