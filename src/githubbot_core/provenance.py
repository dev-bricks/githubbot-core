"""Canonical GitHub provenance templates, parsers, validators, and CLI hooks.

Implements ``ellmos.github-provenance.v1`` for:
  1. Git commits and annotated tags (``Agent-Actor``, ``Agent-Model``,
     ``Agent-Session``, ``Agent-Task`` trailers + ``human@<HOST>`` opt-out).
  2. Pull request descriptions (``### Herkunftsvermerk (ellmos.github-provenance.v1)``).
  3. Issues, PR reviews, and comments (HTML metadata comment + visible footer).

CLI entry points (for ``commit-msg``, ``pre-push``, and ``PreToolUse`` hooks):
  python -m githubbot_core.provenance check-commit-msg <file-or-dash> [--json]
  python -m githubbot_core.provenance check-pr-body <file-or-dash> [--json]
  python -m githubbot_core.provenance check-comment <file-or-dash> [--json]
  python -m githubbot_core.provenance format --kind commit|pr|comment ...
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

SCHEMA = "ellmos.github-provenance.v1"
COMMIT_TRAILER_KEYS = ("Agent-Actor", "Agent-Model", "Agent-Session", "Agent-Task")
PR_HEADING = f"### Herkunftsvermerk ({SCHEMA})"

_ACTOR_RE = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9._-]+$")
_HUMAN_ACTOR_RE = re.compile(r"^human@[A-Za-z0-9._-]+$", re.IGNORECASE)
_PR_FIELD_RES = {
    "actor": re.compile(r"^\s*-\s*\*\*Akteur:\*\*\s*`([^`]+)`\s*$", re.MULTILINE),
    "model": re.compile(r"^\s*-\s*\*\*Modell:\*\*\s*`([^`]+)`\s*$", re.MULTILINE),
    "session": re.compile(r"^\s*-\s*\*\*Sitzung:\*\*\s*`([^`]+)`\s*$", re.MULTILINE),
    "ticket": re.compile(r"^\s*-\s*\*\*Auftrag\s*/\s*Ticket:\*\*\s*`([^`]+)`\s*$", re.MULTILINE),
    "second_model_review": re.compile(
        r"^\s*-\s*\*\*Zweitmodell-Review:\*\*\s*`([^`]+)`",
        re.MULTILINE,
    ),
}
_COMMENT_HTML_RE = re.compile(
    r"<!--\s*provenance:\s*"
    r"actor=([^;\n>]+);\s*"
    r"model=([^;\n>]+);\s*"
    r"session=([^;\n>]+);\s*"
    r"ticket=([^;\n>]+?)\s*-->",
)
_COMMENT_VISIBLE_RE = re.compile(
    r"\*Herkunft:\s*`([^`]+)`\s*·\s*Modell:\s*`([^`]+)`\s*·\s*Sitzung:\s*`([^`]+)`\s*·\s*Auftrag:\s*`([^`]+)`\*"
)


@dataclass(frozen=True)
class ProvenanceContext:
    """Structured actor/model/session/ticket context for ``ellmos.github-provenance.v1``."""

    actor: str
    model: str
    session: str
    ticket: str
    second_model_review: Optional[str] = None
    schema: str = SCHEMA

    def validate(self) -> tuple[str, ...]:
        errors: list[str] = []
        if not self.actor or not _ACTOR_RE.fullmatch(self.actor.strip()):
            errors.append(f"actor must match '<actor>@<HOST>': {self.actor!r}")
        if not self.model or not self.model.strip():
            errors.append("model must be non-empty")
        if not self.session or not self.session.strip():
            errors.append("session must be non-empty")
        if not self.ticket or not self.ticket.strip():
            errors.append("ticket must be non-empty")
        return tuple(errors)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema": self.schema,
            "actor": self.actor,
            "model": self.model,
            "session": self.session,
            "ticket": self.ticket,
        }
        if self.second_model_review:
            out["second_model_review"] = self.second_model_review
        return out

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> ProvenanceContext:
        actor = str(data.get("actor") or "").strip()
        model = str(data.get("model") or "").strip()
        session = str(data.get("session") or data.get("session_id") or "").strip()
        ticket = str(data.get("ticket") or data.get("task") or data.get("ticket_id") or "").strip()
        second = str(data.get("second_model_review") or "").strip() or None
        return cls(
            actor=actor,
            model=model,
            session=session,
            ticket=ticket,
            second_model_review=second,
        )

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> ProvenanceContext:
        src = os.environ if env is None else env
        host = socket.gethostname().split(".", 1)[0] or "unknown-host"
        actor = (src.get("ELLMOS_AGENT_ACTOR") or src.get("GITHUBBOT_AGENT_ACTOR") or "").strip()
        if not actor:
            actor = f"githubbot@{host}"
        model = (src.get("ELLMOS_AGENT_MODEL") or src.get("GITHUBBOT_AGENT_MODEL") or "unknown-model").strip()
        session = (
            src.get("ELLMOS_AGENT_SESSION")
            or src.get("GITHUBBOT_AGENT_SESSION")
            or "unknown-session"
        ).strip()
        ticket = (
            src.get("ELLMOS_AGENT_TASK")
            or src.get("ELLMOS_AGENT_TICKET")
            or src.get("GITHUBBOT_AGENT_TICKET")
            or "none"
        ).strip()
        second = (src.get("ELLMOS_SECOND_MODEL_REVIEW") or "").strip() or None
        return cls(
            actor=actor,
            model=model,
            session=session,
            ticket=ticket,
            second_model_review=second,
        )


@dataclass(frozen=True)
class ProvenanceValidationResult:
    valid: bool
    kind: str
    schema: str = SCHEMA
    parsed: Mapping[str, str] = ()  # type: ignore[assignment]
    errors: tuple[str, ...] = ()
    is_human: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "kind": self.kind,
            "valid": self.valid,
            "is_human": self.is_human,
            "parsed": dict(self.parsed),
            "errors": list(self.errors),
        }


# ---------------------------------------------------------------------------
# 1. Git Commit & Annotated Tag Trailers
# ---------------------------------------------------------------------------


def format_commit_trailers(ctx: ProvenanceContext) -> str:
    errs = ctx.validate()
    if errs:
        raise ValueError("invalid provenance context: " + "; ".join(errs))
    return "\n".join(
        (
            f"Agent-Actor: {ctx.actor.strip()}",
            f"Agent-Model: {ctx.model.strip()}",
            f"Agent-Session: {ctx.session.strip()}",
            f"Agent-Task: {ctx.ticket.strip()}",
        )
    )


def parse_commit_trailers(message: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for line in (message or "").splitlines():
        if line.lstrip().startswith("#"):
            continue
        key, sep, val = line.partition(":")
        if not sep:
            continue
        k = key.strip()
        if k in COMMIT_TRAILER_KEYS:
            parsed[k] = val.strip()
    return parsed


def append_commit_trailers(message: str, ctx: ProvenanceContext) -> str:
    errs = ctx.validate()
    if errs:
        raise ValueError("invalid provenance context: " + "; ".join(errs))
    base = (message or "").rstrip()
    existing = parse_commit_trailers(base)
    values = {
        "Agent-Actor": ctx.actor.strip(),
        "Agent-Model": ctx.model.strip(),
        "Agent-Session": ctx.session.strip(),
        "Agent-Task": ctx.ticket.strip(),
    }
    missing = [f"{key}: {values[key]}" for key in COMMIT_TRAILER_KEYS if not existing.get(key)]
    if not missing:
        return base
    sep = "\n" if existing else "\n\n"
    return f"{base}{sep}" + "\n".join(missing)


def validate_commit_message(
    message: str,
    *,
    allow_human_opt_out: bool = True,
) -> ProvenanceValidationResult:
    parsed = parse_commit_trailers(message)
    actor = parsed.get("Agent-Actor", "")
    is_human = bool(actor and _HUMAN_ACTOR_RE.fullmatch(actor))
    if is_human and allow_human_opt_out:
        return ProvenanceValidationResult(
            valid=True,
            kind="commit",
            parsed=parsed,
            errors=(),
            is_human=True,
        )
    errors: list[str] = []
    for key in COMMIT_TRAILER_KEYS:
        if not parsed.get(key):
            errors.append(f"missing required trailer: {key}")
    if actor and not _ACTOR_RE.fullmatch(actor):
        errors.append(f"Agent-Actor must match '<actor>@<HOST>': {actor!r}")
    return ProvenanceValidationResult(
        valid=len(errors) == 0,
        kind="commit",
        parsed=parsed,
        errors=tuple(errors),
        is_human=is_human,
    )


# ---------------------------------------------------------------------------
# 2. Pull Request Body Provenance Block
# ---------------------------------------------------------------------------


def format_pr_provenance_block(ctx: ProvenanceContext) -> str:
    errs = ctx.validate()
    if errs:
        raise ValueError("invalid provenance context: " + "; ".join(errs))
    lines = [
        "---",
        PR_HEADING,
        f"- **Akteur:** `{ctx.actor.strip()}`",
        f"- **Modell:** `{ctx.model.strip()}`",
        f"- **Sitzung:** `{ctx.session.strip()}`",
        f"- **Auftrag / Ticket:** `{ctx.ticket.strip()}`",
    ]
    if ctx.second_model_review:
        lines.append(f"- **Zweitmodell-Review:** `{ctx.second_model_review.strip()}`")
    return "\n".join(lines)


def parse_pr_provenance(body: str) -> dict[str, str]:
    text = body or ""
    idx = text.find(PR_HEADING)
    if idx < 0:
        return {}
    section = text[idx:]
    parsed: dict[str, str] = {}
    for field_name, pattern in _PR_FIELD_RES.items():
        match = pattern.search(section)
        if match:
            parsed[field_name] = match.group(1).strip()
    return parsed


def validate_pr_body(body: str) -> ProvenanceValidationResult:
    text = body or ""
    errors: list[str] = []
    if PR_HEADING not in text:
        errors.append(f"missing required heading: {PR_HEADING}")
    parsed = parse_pr_provenance(text)
    for field_name in ("actor", "model", "session", "ticket"):
        if not parsed.get(field_name):
            errors.append(f"missing required PR provenance field: {field_name}")
    actor = parsed.get("actor", "")
    if actor and not _ACTOR_RE.fullmatch(actor):
        errors.append(f"PR provenance actor must match '<actor>@<HOST>': {actor!r}")
    return ProvenanceValidationResult(
        valid=len(errors) == 0,
        kind="pr",
        parsed=parsed,
        errors=tuple(errors),
        is_human=bool(actor and _HUMAN_ACTOR_RE.fullmatch(actor)),
    )


def inject_pr_provenance(body: str, ctx: ProvenanceContext) -> str:
    if validate_pr_body(body).valid:
        return body
    block = format_pr_provenance_block(ctx)
    base = (body or "").rstrip()
    return f"{base}\n\n{block}" if base else block


# ---------------------------------------------------------------------------
# 3. Issues, PR Reviews & Comments Footer
# ---------------------------------------------------------------------------


def format_comment_provenance(ctx: ProvenanceContext) -> str:
    errs = ctx.validate()
    if errs:
        raise ValueError("invalid provenance context: " + "; ".join(errs))
    a, m, s, t = ctx.actor.strip(), ctx.model.strip(), ctx.session.strip(), ctx.ticket.strip()
    return (
        f"<!-- provenance: actor={a}; model={m}; session={s}; ticket={t} -->\n"
        f"*Herkunft: `{a}` · Modell: `{m}` · Sitzung: `{s}` · Auftrag: `{t}`*"
    )


def parse_comment_provenance(body: str) -> dict[str, str]:
    text = body or ""
    m = _COMMENT_HTML_RE.search(text)
    if not m:
        return {}
    return {
        "actor": m.group(1).strip(),
        "model": m.group(2).strip(),
        "session": m.group(3).strip(),
        "ticket": m.group(4).strip(),
    }


def validate_comment_body(body: str) -> ProvenanceValidationResult:
    text = body or ""
    errors: list[str] = []
    parsed = parse_comment_provenance(text)
    if not parsed:
        errors.append("missing HTML provenance comment (<!-- provenance: ... -->)")
    vis_match = _COMMENT_VISIBLE_RE.search(text)
    if not vis_match:
        errors.append("missing visible provenance footer line (*Herkunft: ...*)")
    if parsed:
        for field_name in ("actor", "model", "session", "ticket"):
            if not parsed.get(field_name):
                errors.append(f"missing comment provenance field: {field_name}")
        actor = parsed.get("actor", "")
        if actor and not _ACTOR_RE.fullmatch(actor):
            errors.append(f"comment provenance actor must match '<actor>@<HOST>': {actor!r}")
        if vis_match:
            vis_tuple = tuple(g.strip() for g in vis_match.groups())
            html_tuple = (parsed["actor"], parsed["model"], parsed["session"], parsed["ticket"])
            if vis_tuple != html_tuple:
                errors.append("HTML provenance metadata does not match visible footer")
    return ProvenanceValidationResult(
        valid=len(errors) == 0,
        kind="comment",
        parsed=parsed,
        errors=tuple(errors),
        is_human=bool(parsed.get("actor") and _HUMAN_ACTOR_RE.fullmatch(parsed["actor"])),
    )


def inject_comment_provenance(body: str, ctx: ProvenanceContext) -> str:
    if validate_comment_body(body).valid:
        return body
    footer = format_comment_provenance(ctx)
    base = (body or "").rstrip()
    return f"{base}\n\n{footer}" if base else footer


def resolve_context_from_action(
    params: Mapping[str, Any],
    config: Mapping[str, Any],
) -> tuple[Optional[ProvenanceContext], bool]:
    """Extract optional ``ProvenanceContext`` and enforce flag from typed-action inputs."""
    cfg = config.get("provenance") if isinstance(config.get("provenance"), Mapping) else {}
    enforce = bool(cfg.get("enforce")) or bool(params.get("enforce_provenance"))
    raw_ctx = params.get("provenance")
    if isinstance(raw_ctx, ProvenanceContext):
        return raw_ctx, enforce
    if isinstance(raw_ctx, Mapping):
        ctx = ProvenanceContext.from_mapping(raw_ctx)
        return (ctx if not ctx.validate() else None), enforce
    if isinstance(cfg, Mapping) and any(cfg.get(k) for k in ("actor", "model", "session", "ticket")):
        ctx = ProvenanceContext.from_mapping(cfg)
        return (ctx if not ctx.validate() else None), enforce
    return None, enforce


# ---------------------------------------------------------------------------
# CLI Entry Point (commit-msg / pre-push / PreToolUse hooks)
# ---------------------------------------------------------------------------


def _read_text_arg(source: str) -> str:
    if source == "-":
        return sys.stdin.read()
    return Path(source).read_text(encoding="utf-8")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m githubbot_core.provenance",
        description="Validate or format ellmos.github-provenance.v1 metadata.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_commit = sub.add_parser("check-commit-msg", help="Validate commit/tag message trailers")
    p_commit.add_argument("source", help="Path to commit message file or '-' for stdin")
    p_commit.add_argument("--json", action="store_true", dest="as_json")
    p_commit.add_argument("--no-human-opt-out", action="store_true")

    p_pr = sub.add_parser("check-pr-body", help="Validate PR description provenance block")
    p_pr.add_argument("source", help="Path to PR body file or '-' for stdin")
    p_pr.add_argument("--json", action="store_true", dest="as_json")

    p_comment = sub.add_parser("check-comment", help="Validate issue/PR comment or review footer")
    p_comment.add_argument("source", help="Path to comment file or '-' for stdin")
    p_comment.add_argument("--json", action="store_true", dest="as_json")

    p_fmt = sub.add_parser("format", help="Render canonical provenance template")
    p_fmt.add_argument("--kind", choices=("commit", "pr", "comment"), required=True)
    p_fmt.add_argument("--actor", required=True)
    p_fmt.add_argument("--model", required=True)
    p_fmt.add_argument("--session", required=True)
    p_fmt.add_argument("--ticket", required=True)
    p_fmt.add_argument("--second-model-review", default=None)

    args = parser.parse_args(argv)
    if args.cmd == "format":
        ctx = ProvenanceContext(
            actor=args.actor,
            model=args.model,
            session=args.session,
            ticket=args.ticket,
            second_model_review=args.second_model_review,
        )
        if args.kind == "commit":
            print(format_commit_trailers(ctx))
        elif args.kind == "pr":
            print(format_pr_provenance_block(ctx))
        else:
            print(format_comment_provenance(ctx))
        return 0

    try:
        text = _read_text_arg(args.source)
    except OSError as exc:
        print(f"provenance: could not read {args.source}: {exc}", file=sys.stderr)
        return 2

    if args.cmd == "check-commit-msg":
        res = validate_commit_message(text, allow_human_opt_out=not args.no_human_opt_out)
    elif args.cmd == "check-pr-body":
        res = validate_pr_body(text)
    else:
        res = validate_comment_body(text)

    if args.as_json:
        print(json.dumps(res.to_dict(), ensure_ascii=False))
    elif not res.valid:
        print(
            f"provenance ({SCHEMA}) check failed for {res.kind}: " + "; ".join(res.errors),
            file=sys.stderr,
        )
    return 0 if res.valid else 2


if __name__ == "__main__":
    raise SystemExit(main())
