"""Tests for scripts/cosign_sign_retry.py — RULE-REL2.

No cosign and no network: the runner and the sleep are injected, so the retry
schedule is exercised without signing anything.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import scripts.cosign_sign_retry as retry

_ROOT = Path(__file__).resolve().parent.parent


class _FakeCosign:
    """Fails the first ``failures`` calls, then succeeds."""

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls: list[list[str]] = []

    def __call__(self, argv, **_kw):
        self.calls.append(list(argv))
        return SimpleNamespace(returncode=1 if len(self.calls) <= self.failures else 0)


def test_a_failed_upload_is_retried_until_it_signs():
    cosign = _FakeCosign(failures=2)
    waits: list[float] = []

    rc = retry.sign("NetSentinel-2.6.2.msix", "NetSentinel-2.6.2.msix.bundle",
                    run=cosign, sleep=waits.append)

    assert rc == 0
    assert len(cosign.calls) == 3
    assert cosign.calls[0] == ["cosign", "sign-blob", "--yes",
                               "--bundle", "NetSentinel-2.6.2.msix.bundle",
                               "NetSentinel-2.6.2.msix"]
    assert len(waits) == 2
    assert waits[1] > waits[0] > 0


def test_it_gives_up_after_the_last_attempt_without_a_final_wait():
    cosign = _FakeCosign(failures=99)
    waits: list[float] = []

    rc = retry.sign("a.exe", "a.exe.bundle", attempts=4, run=cosign, sleep=waits.append)

    assert rc != 0
    assert len(cosign.calls) == 4
    assert len(waits) == 3


def test_release_workflow_signs_only_through_the_retry_script():
    workflow = (_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

    assert "cosign sign-blob" not in workflow, (
        "release.yml calls cosign directly: route it through scripts/cosign_sign_retry.py, "
        "or one failed transparency-log upload fails the whole release (RULE-REL2)"
    )
    assert workflow.count("python scripts/cosign_sign_retry.py") == 2
