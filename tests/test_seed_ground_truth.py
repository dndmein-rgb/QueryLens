"""The committed answer key must match what the generator produces.

If this fails, the file is stale. Regenerate it with:

    uv run python -m querylens.seed.generate --dry-run

and commit the result. Do not edit the numbers by hand.
"""

import json
from pathlib import Path

from querylens.seed.generate import generate

GROUND_TRUTH = Path("infra/seed/ground_truth.json")


def test_committed_ground_truth_matches_generator() -> None:
    committed: dict[str, object] = json.loads(GROUND_TRUTH.read_text())
    seed = committed["seed"]
    assert isinstance(seed, int)
    assert committed == generate(seed).ground_truth
