from __future__ import annotations

import json

from app.scripts._demo_utils import write_summary
from opencareerbazaar_shared.logging import get_logger


def test_write_summary_stores_and_prints_the_counts(tmp_path, capsys) -> None:
    write_summary(tmp_path / "out", {"completed": 9, "failed": 1}, get_logger("api"))

    stored = tmp_path / "out" / "_summary.json"
    assert json.loads(stored.read_text()) == {"completed": 9, "failed": 1}
    printed = capsys.readouterr().out
    assert '"completed": 9' in printed
    assert str(stored) in printed
