"""Closing is opt-in and limited to heads proven contained in current main."""

import copy

import pytest

from githubbot_core import actions, typed_actions
from githubbot_core.actions import Action
from githubbot_core.config import default_config, merge_layers
from githubbot_core.multibot import permission_contract, policy_settings

REPO = "example-org/example-repo"
SHA, MAIN, OTHER = "a" * 40, "b" * 40, "c" * 40
HEAD_TREE, MAIN_TREE = "d" * 40, "e" * 40
ENDPOINT = f"repos/{REPO}/pulls/7"


def config(*, enabled=True, policy=True, repos=None):
    return merge_layers(
        [
            ("default", default_config()),
            (
                "instance",
                {
                    "permissions": {"enabled": ["pr.close"] if enabled else [], "write_owners": ["example-org"]},
                    "multi_bot": {"merge_account": "example-bot", "policy": {"close_integrated_prs": policy}},
                    "typed_actions": {"close_repositories": [REPO] if repos is None else repos},
                },
            ),
        ]
    )


def action(**overrides):
    return Action(
        "pr.close",
        {"repo": REPO, "number": 7, "sha": SHA, "integration_sha": MAIN, "reason": "integrated", **overrides},
    )


class Transport:
    def __init__(self):
        self.login = "example-bot"
        self.branch = "main"
        self.ref = {"object": {"sha": MAIN, "type": "commit"}}
        self.pull = {
            "number": 7,
            "state": "open",
            "merged": False,
            "head": {"sha": SHA},
            "draft": True,
            "base": {"ref": "stacked-worker", "repo": {"full_name": REPO}},
        }
        self.proof = {"status": "ahead", "base_commit": {"sha": SHA}, "merge_base_commit": {"sha": SHA}}
        self.files = []
        self.trees = {HEAD_TREE: {"truncated": False, "tree": []}, MAIN_TREE: {"truncated": False, "tree": []}}
        self.pull_answers = []
        self.ref_answers = []
        self.errors = {}
        self.write_error = None
        self.readback_changes = {}
        self.writes, self.reads = [], []

    def get(self, endpoint):
        self.reads.append(endpoint)
        if endpoint == "user":
            data = {"login": self.login}
        elif endpoint == f"repos/{REPO}":
            data = {"default_branch": self.branch, "full_name": REPO}
        elif endpoint.startswith(f"repos/{REPO}/git/ref/heads/"):
            data = self.ref_answers.pop(0) if self.ref_answers else self.ref
        elif endpoint == ENDPOINT:
            data = self.pull_answers.pop(0) if self.pull_answers else self.pull
        elif endpoint.startswith(f"repos/{REPO}/compare/{SHA}..."):
            data = self.proof
        elif endpoint == f"repos/{REPO}/git/commits/{SHA}":
            data = {"tree": {"sha": HEAD_TREE}}
        elif endpoint == f"repos/{REPO}/git/commits/{MAIN}":
            data = {"tree": {"sha": MAIN_TREE}}
        elif endpoint.startswith(f"repos/{REPO}/git/trees/"):
            data = self.trees[endpoint.split("/git/trees/")[1].split("?")[0]]
        else:
            raise AssertionError(endpoint)
        return copy.deepcopy(data), self.errors.get(endpoint)

    def get_paginated(self, endpoint):
        assert endpoint == f"{ENDPOINT}/files?per_page=100", endpoint
        self.reads.append(endpoint)
        return copy.deepcopy(self.files), self.errors.get(endpoint)

    def request(self, method, endpoint, body):
        assert (method, endpoint, body) == ("PATCH", ENDPOINT, {"state": "closed"})
        self.writes.append((method, endpoint, body))
        self.pull.update(state="closed", **self.readback_changes)
        return copy.deepcopy(self.pull), self.write_error


def apply(transport, item=None, cfg=None, **kwargs):
    return actions.apply([item or action()], transport, cfg or config(), **kwargs)


def test_opt_in_preview_and_permission_contract():
    assert "pr.close" not in default_config()["permissions"]["enabled"]
    assert policy_settings({})["close_integrated_prs"] is False
    assert actions.preview([action()], config())["writes"] == 0
    assert permission_contract(config(), [])["permissions"]["effective_enabled"] == ["pr.close"]
    for cfg in [config(enabled=False), config(policy=False), config(repos=[]), config(repos=["other/repo"])]:
        t = Transport()
        assert apply(t, cfg=cfg)["receipts"][0]["status"] == "denied"
        assert not t.reads and not t.writes
    with pytest.raises(ValueError):
        policy_settings({"close_integrated_prs": "true"})


@pytest.mark.parametrize(
    "overrides",
    [
        {"sha": "short"},
        {"integration_sha": "short"},
        {"integration_sha": MAIN.upper()},
        {"number": 0},
        {"number": -1},
        {"number": True},
        {"reason": "obsolete"},
        {"reason": None},
        {"repo": "../bad/repo"},
    ],
)
def test_invalid_parameters_never_read_or_write(overrides):
    t = Transport()
    assert apply(t, action(**overrides))["receipts"][0]["status"] == "denied"
    assert not t.reads and not t.writes


@pytest.mark.parametrize("repos", ["*", ["*"], [None], [REPO, "../bad/repo"], {}])
def test_malformed_scopes_are_not_wildcards(repos):
    t = Transport()
    assert apply(t, cfg=config(repos=repos))["receipts"][0]["status"] == "denied"
    assert not t.reads and not t.writes


def test_integrated_draft_or_stack_can_close_with_exact_readback():
    t = Transport()
    receipt = apply(t)["receipts"][0]
    assert receipt["status"] == "applied"
    assert receipt["readback"] == {
        "closed": True,
        "merged": False,
        "head": SHA,
        "integration_sha": MAIN,
        "reason": "integrated",
        "account": "example-bot",
    }
    assert t.writes == [("PATCH", ENDPOINT, {"state": "closed"})]
    assert t.reads.count(ENDPOINT) == 3
    assert t.reads.count("user") == 4  # both central checks plus both existing close checks


def test_identical_head_and_default_branch_can_close():
    t = Transport()
    t.ref["object"]["sha"] = SHA
    t.proof["status"] = "identical"
    assert apply(t, action(integration_sha=SHA))["receipts"][0]["status"] == "applied"


@pytest.mark.parametrize(
    "change",
    [
        {"status": "diverged"},
        {"status": "behind"},
        {"merge_base_commit": {"sha": OTHER}},
        {"base_commit": {"sha": OTHER}},
        {"merge_base_commit": None},
        {"status": "identical"},
    ],
)
def test_unproven_ancestry_never_closes(change):
    t = Transport()
    t.proof.update(change)
    assert apply(t)["receipts"][0]["status"] == "failed"
    assert not t.writes


@pytest.mark.parametrize(
    "change",
    [
        {"head": {"sha": OTHER}},
        {"head": None},
        {"state": "closed"},
        {"merged": True},
        {"merged": None},
        {"number": 8},
        {"base": {"repo": {"full_name": "foreign/repo"}}},
    ],
)
def test_initial_and_last_moment_head_or_target_changes_stop_before_patch(change):
    for last_moment in [False, True]:
        t = Transport()
        changed = {**t.pull, **change}
        if last_moment:
            t.pull_answers = [copy.deepcopy(t.pull), changed]
        else:
            t.pull = changed
        assert apply(t)["receipts"][0]["status"] == "failed"
        assert not t.writes


def test_identity_default_branch_movement_and_api_errors_fail_closed():
    for last_moment in [False, True]:
        t = Transport()
        changed = {"object": {"sha": OTHER, "type": "commit"}}
        t.ref_answers = [copy.deepcopy(t.ref), changed] if last_moment else [changed]
        assert apply(t)["receipts"][0]["status"] == "failed"
        assert not t.writes
    for endpoint in ["user", f"repos/{REPO}", ENDPOINT, f"repos/{REPO}/compare/{SHA}...{MAIN}"]:
        t = Transport()
        t.errors[endpoint] = "unreadable"
        expected = "denied" if endpoint in {"user", f"repos/{REPO}"} else "failed"
        assert apply(t)["receipts"][0]["status"] == expected
        assert not t.writes
    t = Transport()
    t.login = "other-account"
    assert apply(t)["receipts"][0]["status"] == "denied"
    assert not t.writes


def test_write_timeout_or_readback_race_never_claims_success_or_retries(tmp_path):
    t = Transport()
    t.write_error = "timeout"
    assert apply(t)["receipts"][0]["status"] == "failed"
    assert len(t.writes) == 1
    assert apply(t)["receipts"][0]["status"] == "failed"
    assert len(t.writes) == 1
    for index, changes in enumerate([{"head": {"sha": OTHER}}, {"merged": True}, {"number": 8}]):
        from githubbot_core.coordination import Coordinator

        t = Transport()
        t.coordinator = Coordinator(tmp_path / str(index))
        t.readback_changes = changes
        assert apply(t)["receipts"][0]["status"] == "failed"
        assert len(t.writes) == 1


def test_plan_binding_duplicate_receipt_and_direct_executor_permission(tmp_path):
    t = Transport()
    result = apply(t, expected_plan_sha256="wrong")
    assert result["writes"] == 0 and not t.reads and not t.writes
    store = tmp_path / "receipts.jsonl"
    assert apply(t, receipt_store=store)["receipts"][0]["status"] == "applied"
    assert apply(t, receipt_store=store)["receipts"][0]["status"] == "skipped_duplicate"
    assert len(t.writes) == 1
    t = Transport()
    _, error = typed_actions.exec_close(t, action().params, config(enabled=False))
    assert error and not t.reads and not t.writes


# --- second proof: content equality for squash / rewritten merges ----------------------------------------------------

BLOB_A, BLOB_B, BLOB_D, BLOB_E = "1" * 40, "2" * 40, "3" * 40, "4" * 40


def entry(path, blob, mode="100644", kind="blob"):
    return {"path": path, "mode": mode, "type": kind, "sha": blob}


def squash(t):
    """A squash-merged pull request: its head is NOT in main's history (diverged), but every touched file is identical there."""
    t.proof.update(status="diverged", merge_base_commit={"sha": OTHER})
    t.pull["changed_files"] = 4
    t.files = [
        {"filename": "a.py", "status": "modified", "sha": BLOB_A},
        {"filename": "b.py", "status": "added", "sha": BLOB_B},
        {"filename": "c.py", "status": "removed", "sha": "9" * 40},
        {"filename": "e.py", "status": "renamed", "sha": BLOB_E, "previous_filename": "d.py"},
    ]
    shared = [entry("a.py", BLOB_A), entry("b.py", BLOB_B), entry("e.py", BLOB_E), entry("untouched.txt", "7" * 40)]
    t.trees[HEAD_TREE]["tree"] = list(shared)
    t.trees[MAIN_TREE]["tree"] = list(shared) + [
        entry("later-change.txt", "8" * 40)
    ]  # main has moved on: irrelevant files differ
    return t


def test_a_squash_merged_pull_closes_on_content_equality_and_the_receipt_names_the_proof():
    t = squash(Transport())
    receipt = apply(t)["receipts"][0]
    assert receipt["status"] == "applied", receipt
    assert receipt["readback"]["proof"] == "content" and receipt["readback"]["proved_files"] == 4
    assert t.writes == [("PATCH", ENDPOINT, {"state": "closed"})]


def test_the_commit_proof_is_tried_first_and_the_content_proof_is_not_read_when_it_holds():
    t = Transport()
    receipt = apply(t)["receipts"][0]
    assert receipt["status"] == "applied" and "proof" not in receipt["readback"]
    assert not any("/git/trees/" in r or r.endswith("/files?per_page=100") for r in t.reads)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda t: t.trees[MAIN_TREE]["tree"].__setitem__(0, entry("a.py", OTHER)),  # negative control: one file differs
        lambda t: t.trees[MAIN_TREE]["tree"].__setitem__(
            0, entry("a.py", BLOB_A, mode="100755")
        ),  # same blob, other mode
        lambda t: t.trees[MAIN_TREE]["tree"].remove(entry("b.py", BLOB_B)),  # an added file is missing
        lambda t: t.trees[MAIN_TREE]["tree"].append(entry("c.py", "9" * 40)),  # a removed file is still there
        lambda t: t.trees[HEAD_TREE]["tree"].append(entry("c.py", "9" * 40)),  # ... or still in the head
        lambda t: t.trees[MAIN_TREE]["tree"].append(entry("d.py", "5" * 40)),  # a renamed file keeps its old path
        lambda t: t.files[3].pop("previous_filename"),
        lambda t: t.files[0].update(sha=OTHER),  # the file list disagrees with the head tree
        lambda t: t.trees[HEAD_TREE]["tree"].__setitem__(0, entry("a.py", BLOB_A, kind="tree")),
        lambda t: t.trees[MAIN_TREE].update(truncated=True),
        lambda t: t.trees[HEAD_TREE].update(truncated=None),
        lambda t: t.trees[MAIN_TREE]["tree"].append(entry("a.py", BLOB_A)),  # duplicate path
        lambda t: t.files.pop(),  # the file list is shorter than changed_files
        lambda t: t.files.append({"filename": "x", "status": "added", "sha": "6" * 40}),
        lambda t: t.pull.update(changed_files=3000),  # at the listing limit
        lambda t: t.pull.pop("changed_files"),
        lambda t: t.pull.update(changed_files=True),
        lambda t: t.files[0].update(status="weird"),
        lambda t: t.files[0].pop("filename"),
        lambda t: t.errors.update({f"{ENDPOINT}/files?per_page=100": "page 2 failed"}),
        lambda t: t.errors.update({f"repos/{REPO}/git/trees/{MAIN_TREE}?recursive=1": "unreadable"}),
        lambda t: t.errors.update({f"repos/{REPO}/git/commits/{SHA}": "unreadable"}),
    ],
)
def test_any_doubt_in_the_content_proof_never_closes(mutate):
    t = squash(Transport())
    mutate(t)
    receipt = apply(t)["receipts"][0]
    assert receipt["status"] == "failed", receipt
    assert not t.writes


def test_a_failed_compare_is_not_replaced_by_the_content_proof():
    t = squash(Transport())
    t.errors[f"repos/{REPO}/compare/{SHA}...{MAIN}"] = "unreadable"
    assert apply(t)["receipts"][0]["status"] == "failed"
    assert not t.writes and not any("/git/trees/" in r for r in t.reads)


def test_the_default_branch_moving_after_the_content_proof_stops_before_the_patch():
    t = squash(Transport())
    t.ref_answers = [copy.deepcopy(t.ref), {"object": {"sha": OTHER, "type": "commit"}}]
    assert apply(t)["receipts"][0]["status"] == "failed"
    assert not t.writes


def test_the_failure_message_names_both_proofs():
    t = squash(Transport())
    t.trees[MAIN_TREE]["tree"][0] = entry("a.py", OTHER)
    receipt = apply(t)["receipts"][0]
    assert "commit ancestry" in receipt["detail"] and "a.py" in receipt["detail"], receipt
