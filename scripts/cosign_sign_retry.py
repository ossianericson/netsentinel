"""
scripts/cosign_sign_retry.py — keyless-sign one release artifact, retrying failed uploads (RULE-REL2).

Usage (called from release.yml):
    python scripts/cosign_sign_retry.py <artifact> <bundle>

Runs ``cosign sign-blob --yes --bundle <bundle> <artifact>``. cosign gives up on a
transparency-log upload after four tries within about a second, so a short Rekor
write outage failed the whole release job: on 2026-12-11 three runs in a row died
on "POST .../api/v1/log/entries giving up after 4 attempt(s)", each on a different
artifact. Each attempt here is a complete, independent signing (fresh key and
certificate); a later success overwrites the bundle, so nothing is left half-signed.

Exit code: 0 once an attempt signs; otherwise the last cosign exit code.
"""

from __future__ import annotations

import subprocess
import sys
import time

ATTEMPTS = 6
WAIT_STEP_S = 20.0   # waits 20, 40, 60, 80, 100 s: about 5 minutes in all


def sign(artifact: str, bundle: str, attempts: int = ATTEMPTS,
         run=subprocess.run, sleep=time.sleep) -> int:
    """Sign ``artifact`` into ``bundle``; retry with growing waits. Returns an exit code."""
    argv = ["cosign", "sign-blob", "--yes", "--bundle", bundle, artifact]
    rc = 1
    for attempt in range(1, attempts + 1):
        rc = run(argv).returncode
        if rc == 0:
            print(f"Signed: {artifact}", flush=True)
            return 0
        if attempt < attempts:
            wait = WAIT_STEP_S * attempt
            print(f"::warning::Signing {artifact} failed (attempt {attempt} of {attempts}); "
                  f"trying again in {wait:.0f} s", flush=True)
            sleep(wait)
    print(f"::error::Signing {artifact} failed {attempts} times; see the cosign output above",
          flush=True)
    return rc


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python scripts/cosign_sign_retry.py <artifact> <bundle>")
    sys.exit(sign(sys.argv[1], sys.argv[2]))
