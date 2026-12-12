"""Stop-signal gate shared by every approve and merge path.

A reviewing instance may stop a pull request in plain text (``Stopp``, ``NICHT MERGEN``,
``do not merge``) or with a structured marker line (for example ``STOPP: reason``,
``STOP: reason``, ``[HOLD]: reason``, ``REQUEST_CHANGES: reason``) in a PR comment, an
inline review comment or a review body, or with a CHANGES_REQUESTED review. Mentioning
``REQUEST_CHANGES`` only in ordinary prose has no effect. Neither has prose that describes a
stop instead of giving one: a hyphenated compound ending in ``-Stopp`` (``Prozess-Stopp``,
``Not-Stopp``; but ``Merge-Stopp`` and ``Mergestopp`` are merge instructions and still hold)
and a capitalised ``STOP`` or ``HOLD`` inside a sentence (``Please HOLD this``).
``STOP`` and ``HOLD`` (capitals only) count when the line starts with them, after optional
decoration, and a separator, punctuation or the end of the line follows (``HOLD this until
Monday``, ``- STOP: reason``, ``**STOP** CI red``). Decoration is any run of characters that are
neither letters nor digits (emoji such as ``🛑 HOLD``, dashes, ``!!!``, ``->``, emphasis,
brackets), at most one enumerator (``1.``, ``12)``, ``a)``) and at most one task box (``[x]``).
It is not decoration to quote, code or mention: ``>`` (except as an arrow after ``-``/``=``),
a backtick, quotation marks, ``(`` and ``~`` before the marker (``"STOP" is a word``,
``(STOP is not needed)``, ``~~STOP~~``) mean no stop; neither does HTML (``<b>STOP</b>``).
``STOPPED``, ``STOP_FILE`` and file names such as ``STOP.MULTI-BOT`` do not count. Whatever
account posted it, the
stop holds
``pr.review`` APPROVE, ``pr.ready`` and ``pr.merge`` until a *later* event lifts it:

* a release line by the same account or by one of ``multi_bot.policy.stop_release_accounts``.
  The line must consist of the formula alone (``STOPP aufgehoben``, ``STOP lifted``,
  ``Merge freigegeben``, ``cleared to merge``; markdown emphasis and a final ``.``/``!``
  are tolerated). Questions, negations or extra words (including colon explanations such as
  ``FREIGABE: ...``) on that line never count, nor do
  blockquote lines (``> ...``, as a quote-reply produces) or lines inside code fences; or
* a later APPROVED review by the same account on a head that is provably newer than
  every head the stop named (GitHub compare status ``ahead``). A stop that names no
  head can only be lifted by the release line. The configured merge account never
  lifts a stop by approving: it is the account that writes.

Dismissed reviews are ignored (dismissal is GitHub's own explicit lift). Unreadable
comments, reviews or timestamps fail closed. If auto-merge is already armed on a held
pull request, the hold reason says so, because GitHub would merge without this gate.
Anchors: lock-master#8 (2026-09-22) and promptboard#8 (2026-11-22), both merged
minutes after a STOPP comment.
"""

from __future__ import annotations

import re
from typing import Callable, Iterable, Optional

_NEGATED = re.compile(r"\b(?:kein(?:e[nr]?)?|no|ohne|without)\s+stopp\b", re.IGNORECASE)
# "Stopp" as the last part of a hyphenated compound ("Prozess-Stopp") describes a stop and is no signal;
# "Stopp-Gate" and "Prozess-Stopp-Gate" (Stopp not last) stay signals, and so does "Merge-Stopp"/"Mergestopp":
# that is an instruction about the merge itself.
_STOP = re.compile(
    r"(?<!\w-)\bstopp\b|\bstopp\b(?=-\w)|\bmerge-?stopp\b|nicht\s+mergen|do[\s-]+not[\s-]+merge|don'?t\s+merge",
    re.IGNORECASE,
)
# STOP/HOLD only in capitals (prose like "stop the job" / "hold on" passes) and only at the start of the line,
# after decoration: "HOLD this until Monday" is an order to the merger, "Please HOLD this" or "Ergebnis: STOP" is prose.
# Not STOPPED / STOP_FILE / STOP.MULTI-BOT (file names).
# Decoration = any run of non-alphanumeric characters (emoji, dashes, bullets, emphasis, brackets, whitespace), then at
# most one enumerator ("1." "12)" "a)") and at most one task box ("[x]"), each followed by more of the same run.
# Not decoration: quote ">" (except as an arrow after "-" or "="), backtick, quotation marks, "(" and "~": a marker there
# is mentioned, quoted or struck out, not given. The run never swallows a task box, so there is one way to match (linear).
_DECO = r"(?:(?![>`\"'„“”‚‘’«»(~]|\[[ xX]\])[\W_]|(?<=[-=])>)*"
_STOP_UPPER_START = re.compile(
    rf"{_DECO}(?:(?:\d+|[^\W\d_])[.)]{_DECO})?(?:\[[ xX]\]{_DECO})?(?:STOP|HOLD)(?![^\W_]|_+[^\W_]|\.\w)"
)
_STOP_MARKER_LINE = re.compile(
    r"(?:\[\s*(?:STOPP|NICHT\s+MERGEN|DO\s+NOT\s+MERGE|DON'T\s+MERGE|HOLD|REQUEST_CHANGES)\s*\]"
    r"|(?:STOPP|NICHT\s+MERGEN|DO\s+NOT\s+MERGE|DON'T\s+MERGE|HOLD|REQUEST_CHANGES)"
    r")(?:\s*[:—-]\s*\S.*)?",
    re.IGNORECASE,
)
_RELEASE_LINE = re.compile(
    r"(?:stopp?\s+(?:ist\s+)?(?:aufgehoben|zurückgenommen)|stop\s+(?:lifted|released|withdrawn)"
    r"|merge\s+freigegeben|cleared\s+to\s+merge)[.!]?",
    re.IGNORECASE,
)
_SHORT_SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
# The accepted release formulas as shown in the HOLD reason; a test keeps them in step with _RELEASE_LINE.
RELEASE_FORMULAS = ("STOPP aufgehoben", "STOP lifted", "Merge freigegeben", "cleared to merge")


def _release_lines(text: str) -> list[tuple[str, bool, bool]]:
    """Return each line, whether it releases a stop, and whether it may carry a marker.

    Quoted lines, lines in code fences and indented lines are neither releases nor stop markers:
    a quote-reply repeats someone else's words, and a code block shows text instead of saying it.
    Any line indented by a tab or four spaces counts as an indented code block.
    """
    result, fence = [], None
    for raw in text.splitlines():
        stripped = raw.strip()
        marker = re.match(r"(`{3,}|~{3,})", stripped)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
                fence = None
            result.append((raw, False, False))
            continue
        if marker:
            fence = marker[1]
            result.append((raw, False, False))
            continue
        if raw.startswith(("\t", "    ")) or stripped.startswith(">"):
            result.append((raw, False, False))
            continue
        line = re.sub(r"\s+", " ", stripped.strip("*_#").strip())
        # ">" and backticks are deliberately not stripped: a quote line never fullmatches.
        result.append((raw, bool(_RELEASE_LINE.fullmatch(line)), True))
    return result


def _is_release(text: str) -> bool:
    return any(release for _, release, _ in _release_lines(text))


def write_denial(kind: str, params: dict, config: dict) -> Optional[str]:
    """Under an owner account the bot never posts a STOPP release line.

    A release is the act of the stopping instance or the owner. In the owner fallback
    (``multi_bot.owner_fallback``) or under a ``stop_release_accounts`` account the bot
    writes as that account, so its comment with the formula would lift stops itself.
    """
    from .multibot import policy_settings

    settings = config.get("multi_bot") or {}
    try:
        owners = {a.casefold() for a in policy_settings(settings.get("policy"))["stop_release_accounts"]}
    except ValueError:
        owners = set()  # an invalid policy already denies through switch_denial/hold_reason
    account = str(settings.get("merge_account") or "").strip().casefold()
    if settings.get("owner_fallback") is not True and account not in owners:
        return None
    body = params.get("body")
    if kind == "api.request":
        if not str(params.get("endpoint", "")).rstrip("/").endswith(("/comments", "/reviews")):
            return None
        body = body.get("body") if isinstance(body, dict) else body
    elif kind not in ("issue.comment", "pr.review"):
        return None
    if isinstance(body, str) and _is_release(body):
        return f"{kind} body contains a STOPP release line; under an owner account the bot never lifts a stop"
    return None


def _stop_match(text: str) -> Optional[str]:
    """Return the text that makes ``text`` a stop signal, or ``None``."""
    for line, release, may_carry_marker in _release_lines(text):
        if not may_carry_marker or release:
            continue
        stripped = line.strip().strip("*_#").strip()
        if _STOP_MARKER_LINE.fullmatch(stripped) or _STOP_UPPER_START.match(line.strip()):
            return stripped[:60]
        cleaned = _NEGATED.sub(" ", line)
        found = _STOP.search(cleaned)
        if found:
            return found[0]
    return None


def _is_stop(text: str) -> bool:
    return _stop_match(text) is not None


def _hold_message(login: str, stop: tuple, owners: set[str]) -> str:
    """Build the HOLD reason: who stopped, what triggered it and how it is lifted."""
    at, _, trigger = stop
    formulas = " / ".join(f'"{formula}"' for formula in RELEASE_FORMULAS)
    lifters = f"by {login!r}" + (f" or by one of {sorted(owners)} (stop_release_accounts)" if owners else "")
    return (
        f"stop signal by {login!r} at {at} is not lifted; approve/merge HOLD; trigger: {trigger}; "
        f"lift: a later line consisting only of {formulas} {lifters}, "
        f"or a later APPROVED review by {login!r} on a provably newer head than the stop named"
    )


def _login(item) -> Optional[str]:
    user = item.get("user") if isinstance(item, dict) else None
    login = user.get("login") if isinstance(user, dict) else None
    return login.casefold() if isinstance(login, str) and login.strip() else None


def _ref(item: dict) -> Optional[str]:
    """Link or id of a comment or review, as far as the API item carries one."""
    url, number = item.get("html_url"), item.get("id")
    return url if isinstance(url, str) and url else (f"id {number}" if isinstance(number, int) else None)


def evaluate(
    comments: list,
    reviews: list,
    release_accounts: Iterable[str] = (),
    *,
    merge_account: str = "",
    is_newer: Callable[[str, str], bool] = lambda old, new: False,
) -> Optional[str]:
    """Return why approve/merge must hold, or ``None``. No I/O except ``is_newer``.

    ``comments`` holds issue comments and inline review comments (the latter carry
    ``original_commit_id``). ``is_newer(old, new)`` must be True only when ``new`` is a
    proven descendant of ``old``; the default proves nothing.
    """
    owners = {account.casefold() for account in release_accounts}
    writer = merge_account.casefold().strip()
    events = []
    if any(not isinstance(item, dict) for item in [*comments, *reviews]):
        return "pull request comment or review unreadable; refusing approve/merge"
    for item in comments:
        login, at, body = _login(item), (item or {}).get("created_at"), (item or {}).get("body")
        if not login or not isinstance(at, str) or not isinstance(body, str):
            return "pull request comment unreadable; refusing approve/merge"
        commit = item.get("original_commit_id") or item.get("commit_id")
        events.append((at, "comment", login, body, commit if isinstance(commit, str) else None, _ref(item)))
    for item in reviews:
        login, state = _login(item), (item or {}).get("state")
        if state in ("PENDING", "DISMISSED"):
            continue
        at, body, commit = item.get("submitted_at"), item.get("body") or "", item.get("commit_id")
        if not login or not isinstance(at, str) or not isinstance(body, str) or not isinstance(commit, str):
            return "pull request review unreadable; refusing approve/merge"
        events.append((at, state, login, body, commit, _ref(item)))
    events.sort(key=lambda event: event[0])

    stops: dict[str, tuple] = {}  # login -> (at, named heads, trigger description)
    for at, kind, login, body, commit, ref in events:
        word = _stop_match(body)
        stop_text = word is not None
        if kind == "APPROVED" and not stop_text:
            named = stops.get(login, (None, set()))[1]
            if login != writer and named and all(is_newer(head, commit) for head in named):
                del stops[login]
            continue
        if kind == "CHANGES_REQUESTED" or stop_text:
            named = set(_SHORT_SHA.findall(body))
            if commit:
                named.add(commit)
            label = "comment" if kind == "comment" else f"{kind} review"
            what = f"{label} {ref}" if ref else label
            stops[login] = (at, named, f"{what}, matched {word!r}" if word else what)
        elif _is_release(body):
            if login in owners:
                stops.clear()
            stops.pop(login, None)
    if not stops:
        return None
    login, stop = min(stops.items(), key=lambda item: item[1][0])
    return _hold_message(login, stop, owners)


def hold_reason(transport, repo: str, number: int, config: dict, pull: Optional[dict] = None) -> Optional[str]:
    """Read all comments and reviews fresh and evaluate them; read failures are a HOLD."""
    from .multibot import policy_settings

    settings = config.get("multi_bot") or {}
    try:
        release_accounts = policy_settings(settings.get("policy"))["stop_release_accounts"]
    except ValueError as exc:
        return f"multi_bot.policy invalid: {exc}"
    lists = {}
    for name, endpoint in (
        ("comments", f"repos/{repo}/issues/{int(number)}/comments?per_page=100"),
        ("inline review comments", f"repos/{repo}/pulls/{int(number)}/comments?per_page=100"),
        ("reviews", f"repos/{repo}/pulls/{int(number)}/reviews?per_page=100"),
    ):
        data, error = transport.get_paginated(endpoint)
        if error or not isinstance(data, list):
            return f"pull request {name} unreadable ({error or 'no list'}); approve/merge HOLD"
        lists[name] = data

    def is_newer(old: str, new: str) -> bool:
        if not _SHORT_SHA.fullmatch(old) or not _SHORT_SHA.fullmatch(new):
            return False
        data, error = transport.get(f"repos/{repo}/compare/{old}...{new}")
        return not error and isinstance(data, dict) and data.get("status") == "ahead"

    reason = evaluate(
        lists["comments"] + lists["inline review comments"],
        lists["reviews"],
        release_accounts,
        merge_account=str(settings.get("merge_account") or ""),
        is_newer=is_newer,
    )
    if reason and isinstance(pull, dict) and pull.get("auto_merge") is not None:
        enabler = ((pull.get("auto_merge") or {}).get("enabled_by") or {}).get("login") or "unknown"
        reason += f"; auto-merge is armed (enabled by {enabler!r}) and GitHub may merge without this gate: disable it"
    return reason
