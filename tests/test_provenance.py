"""TDD tests for B2 (T-20261122-370920224): ellmos.github-provenance.v1 templates, validators, CLI, and typed_actions wiring."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


class _StubTransport:
    def __init__(self, responses: dict[str, object] | None = None) -> None:
        self.responses = dict(responses or {})
        self.posts: list[tuple[str, str, object]] = []

    def get(self, endpoint: str):
        if endpoint in self.responses:
            val = self.responses[endpoint]
            if callable(val):
                return val(), None
            return val, None
        return None, f"missing stub for {endpoint}"

    def get_paginated(self, endpoint: str):
        if endpoint in self.responses:
            return self.responses[endpoint], None
        return [], None

    def request(self, method: str, endpoint: str, body=None):
        self.posts.append((method, endpoint, body))
        if endpoint.endswith("/pulls"):
            return {"number": 42, "html_url": "https://github.com/ellmos-ai/demo/pull/42"}, None
        if endpoint.endswith("/reviews"):
            self.responses[f"{endpoint}/77"] = {
                "id": 77,
                "commit_id": body["commit_id"],
                "state": "COMMENTED",
                "body": body["body"],
                "user": {"login": "ellmos-bot"},
            }
            return {"id": 77}, None
        return {}, None


def test_schema_constant_and_context_from_env() -> None:
    from githubbot_core.provenance import SCHEMA, ProvenanceContext

    assert SCHEMA == "ellmos.github-provenance.v1"
    ctx = ProvenanceContext.from_env(
        {
            "ELLMOS_AGENT_ACTOR": "w6-n1@WORKSTATION-LG",
            "ELLMOS_AGENT_MODEL": "gemini-4-neon-high",
            "ELLMOS_AGENT_SESSION": "sess-99",
            "ELLMOS_AGENT_TASK": "T-20261122-370920224",
            "ELLMOS_SECOND_MODEL_REVIEW": "claude-opus@WORKSTATION-LG",
        }
    )
    assert ctx.actor == "w6-n1@WORKSTATION-LG"
    assert ctx.model == "gemini-4-neon-high"
    assert ctx.session == "sess-99"
    assert ctx.ticket == "T-20261122-370920224"
    assert ctx.second_model_review == "claude-opus@WORKSTATION-LG"


def test_commit_and_tag_trailers_roundtrip_and_human_opt_out() -> None:
    from githubbot_core.provenance import (
        ProvenanceContext,
        append_commit_trailers,
        parse_commit_trailers,
        validate_commit_message,
    )

    ctx = ProvenanceContext(
        actor="w6-n1@WORKSTATION-LG",
        model="gemini-4-neon-high",
        session="sess-1",
        ticket="T-20261122-370920224",
    )
    msg = append_commit_trailers("feat(provenance): enforce trailers", ctx)
    assert msg.splitlines()[0] == "feat(provenance): enforce trailers"
    parsed = parse_commit_trailers(msg)
    assert parsed["Agent-Actor"] == "w6-n1@WORKSTATION-LG"
    assert parsed["Agent-Model"] == "gemini-4-neon-high"
    assert parsed["Agent-Session"] == "sess-1"
    assert parsed["Agent-Task"] == "T-20261122-370920224"

    res = validate_commit_message(msg)
    assert res.valid is True
    assert res.errors == ()

    # Idempotent append
    assert append_commit_trailers(msg, ctx).count("Agent-Actor:") == 1

    # Human commit opt-out
    human_msg = "chore: manual hotfix\n\nAgent-Actor: human@WORKSTATION-LG"
    res_human = validate_commit_message(human_msg, allow_human_opt_out=True)
    assert res_human.valid is True
    assert res_human.is_human is True

    # Missing trailers rejected
    bad = validate_commit_message("feat: anonymous commit")
    assert bad.valid is False
    assert len(bad.errors) >= 4

    # Invalid actor without host rejected
    bad_actor = validate_commit_message(
        "feat: no host\n\nAgent-Actor: bot\nAgent-Model: m\nAgent-Session: s\nAgent-Task: T-1"
    )
    assert bad_actor.valid is False


def test_pr_provenance_block_format_parse_validate_idempotent() -> None:
    from githubbot_core.provenance import (
        ProvenanceContext,
        inject_pr_provenance,
        parse_pr_provenance,
        validate_pr_body,
    )

    ctx = ProvenanceContext(
        actor="w6-n1@WORKSTATION-LG",
        model="gemini-4-neon-high",
        session="sess-pr",
        ticket="T-20261122-370920224",
        second_model_review="codex-gpt@WORKSTATION-LG",
    )
    body = inject_pr_provenance("## Summary\nAdds provenance checks.", ctx)
    assert "### Herkunftsvermerk (ellmos.github-provenance.v1)" in body
    assert "**Akteur:** `w6-n1@WORKSTATION-LG`" in body
    assert "**Zweitmodell-Review:** `codex-gpt@WORKSTATION-LG`" in body

    parsed = parse_pr_provenance(body)
    assert parsed["actor"] == "w6-n1@WORKSTATION-LG"
    assert parsed["model"] == "gemini-4-neon-high"
    assert parsed["session"] == "sess-pr"
    assert parsed["ticket"] == "T-20261122-370920224"
    assert parsed["second_model_review"] == "codex-gpt@WORKSTATION-LG"

    assert validate_pr_body(body).valid is True
    assert inject_pr_provenance(body, ctx).count("### Herkunftsvermerk (ellmos.github-provenance.v1)") == 1
    assert validate_pr_body("Just a plain PR description without block.").valid is False


def test_comment_provenance_footer_format_parse_validate() -> None:
    from githubbot_core.provenance import (
        ProvenanceContext,
        inject_comment_provenance,
        parse_comment_provenance,
        validate_comment_body,
    )

    ctx = ProvenanceContext(
        actor="reviewer@WORKSTATION-LG",
        model="gemini-4-neon-high",
        session="sess-rev",
        ticket="T-20261122-370920224",
    )
    comment = inject_comment_provenance("Looks good after full test suite.", ctx)
    assert (
        "<!-- provenance: actor=reviewer@WORKSTATION-LG; model=gemini-4-neon-high; "
        "session=sess-rev; ticket=T-20261122-370920224 -->"
    ) in comment
    assert "*Herkunft: `reviewer@WORKSTATION-LG`" in comment

    parsed = parse_comment_provenance(comment)
    assert parsed["actor"] == "reviewer@WORKSTATION-LG"
    assert parsed["ticket"] == "T-20261122-370920224"

    assert validate_comment_body(comment).valid is True
    assert inject_comment_provenance(comment, ctx).count("<!-- provenance:") == 1
    assert validate_comment_body("Plain review comment").valid is False


def test_provenance_cli_commands(tmp_path: Path) -> None:
    def _run(*args: str, stdin_text: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "githubbot_core.provenance", *args],
            input=stdin_text,
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )

    fmt_commit = _run(
        "format",
        "--kind",
        "commit",
        "--actor",
        "cli@WORKSTATION-LG",
        "--model",
        "gemini-4-neon-high",
        "--session",
        "s1",
        "--ticket",
        "T-1",
    )
    assert fmt_commit.returncode == 0
    commit_file = tmp_path / "COMMIT_EDITMSG"
    commit_file.write_text("feat: demo\n\n" + fmt_commit.stdout, encoding="utf-8")

    ok_commit = _run("check-commit-msg", str(commit_file), "--json")
    assert ok_commit.returncode == 0
    assert json.loads(ok_commit.stdout)["valid"] is True

    bad_commit = tmp_path / "BAD_MSG"
    bad_commit.write_text("feat: missing trailers\n", encoding="utf-8")
    fail_commit = _run("check-commit-msg", str(bad_commit), "--json")
    assert fail_commit.returncode == 2
    assert json.loads(fail_commit.stdout)["valid"] is False

    fmt_pr = _run(
        "format",
        "--kind",
        "pr",
        "--actor",
        "cli@WORKSTATION-LG",
        "--model",
        "gemini-4-neon-high",
        "--session",
        "s1",
        "--ticket",
        "T-1",
    )
    assert fmt_pr.returncode == 0
    assert _run("check-pr-body", "-", stdin_text="Body\n\n" + fmt_pr.stdout).returncode == 0
    assert _run("check-pr-body", "-", stdin_text="No provenance here").returncode == 2

    fmt_comment = _run(
        "format",
        "--kind",
        "comment",
        "--actor",
        "cli@WORKSTATION-LG",
        "--model",
        "gemini-4-neon-high",
        "--session",
        "s1",
        "--ticket",
        "T-1",
    )
    assert fmt_comment.returncode == 0
    assert _run("check-comment", "-", stdin_text="Comment\n\n" + fmt_comment.stdout).returncode == 0
    assert _run("check-comment", "-", stdin_text="Plain comment").returncode == 2


def test_typed_actions_pr_create_injects_and_enforces_provenance() -> None:
    from githubbot_core import typed_actions
    from githubbot_core.provenance import ProvenanceContext, validate_pr_body

    transport = _StubTransport({"repos/ellmos-ai/demo": {"default_branch": "main"}})
    ctx = ProvenanceContext(
        actor="bot@WORKSTATION-LG",
        model="gemini-4-neon-high",
        session="sess-42",
        ticket="T-20261122-370920224",
    )
    res, err = typed_actions.exec_create_pr(
        transport,
        {
            "repo": "ellmos-ai/demo",
            "branch": "bot/fix-1",
            "title": "Fix bug",
            "body": "Fixes the issue.",
            "provenance": ctx,
        },
        {},
    )
    assert err is None
    assert res["readback"]["number"] == 42
    posted_body = transport.posts[-1][2]["body"]
    assert validate_pr_body(posted_body).valid is True

    # Fail-closed when enforce=True and neither body provenance nor context is provided
    transport2 = _StubTransport({"repos/ellmos-ai/demo": {"default_branch": "main"}})
    res2, err2 = typed_actions.exec_create_pr(
        transport2,
        {
            "repo": "ellmos-ai/demo",
            "branch": "bot/fix-2",
            "title": "Fix bug",
            "body": "No provenance block.",
        },
        {"provenance": {"enforce": True}},
    )
    assert res2 is None
    assert err2 and "provenance" in err2.lower()
    assert transport2.posts == []


def test_typed_actions_pr_review_injects_and_enforces_provenance() -> None:
    from githubbot_core import typed_actions
    from githubbot_core.provenance import validate_comment_body

    sha = "a" * 40
    pull_data = {
        "number": 7,
        "state": "open",
        "draft": False,
        "merged": False,
        "head": {"sha": sha, "repo": {"full_name": "ellmos-ai/demo"}},
        "base": {"ref": "main", "repo": {"full_name": "ellmos-ai/demo"}},
    }
    config = {
        "permissions": {"enabled": ["pr.review"], "ceiling": ["pr.review"]},
        "multi_bot": {"merge_account": "ellmos-bot", "policy": {"publish_reviews": True}},
        "provenance": {
            "enforce": True,
            "actor": "ellmos-bot@WORKSTATION-LG",
            "model": "gemini-4-neon-high",
            "session": "sess-rev-7",
            "ticket": "T-20261122-370920224",
        },
    }
    transport = _StubTransport(
        {
            "user": {"login": "ellmos-bot"},
            "repos/ellmos-ai/demo": {"default_branch": "main"},
            "repos/ellmos-ai/demo/pulls/7": pull_data,
            "repos/ellmos-ai/demo/pulls/7/reviews?per_page=100&page=1": [],
        }
    )
    res, err = typed_actions.exec_review(
        transport,
        {
            "repo": "ellmos-ai/demo",
            "number": 7,
            "sha": sha,
            "event": "COMMENT",
            "body": "Verified cleanly.",
        },
        config,
    )
    assert err is None, err
    assert res["readback"]["review_id"] == 77
    posted_review_body = transport.posts[-1][2]["body"]
    assert validate_comment_body(posted_review_body).valid is True

    # Fail-closed when enforce=True without context and without footer in body
    config_strict = {
        "permissions": {"enabled": ["pr.review"], "ceiling": ["pr.review"]},
        "multi_bot": {"merge_account": "ellmos-bot", "policy": {"publish_reviews": True}},
        "provenance": {"enforce": True},
    }
    transport2 = _StubTransport(
        {
            "user": {"login": "ellmos-bot"},
            "repos/ellmos-ai/demo": {"default_branch": "main"},
            "repos/ellmos-ai/demo/pulls/7": pull_data,
            "repos/ellmos-ai/demo/pulls/7/reviews?per_page=100&page=1": [],
        }
    )
    res2, err2 = typed_actions.exec_review(
        transport2,
        {
            "repo": "ellmos-ai/demo",
            "number": 7,
            "sha": sha,
            "event": "COMMENT",
            "body": "Missing provenance.",
        },
        config_strict,
    )
    assert res2 is None
    assert err2 and "provenance" in err2.lower()
    assert transport2.posts == []
