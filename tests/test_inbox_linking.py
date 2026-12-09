"""Regression test for the channel-link scramble bug.

Root cause was: display numbers were recycled after a question resolved, so a
stale/delayed reply (or an extra digest re-post) could resolve a number to a
DIFFERENT question and link that question's channel to the wrong donor.

The Discord numbered-reply loop is retired (open items are now triaged as tasks
in the web app, resolved via server.resolveTagging — which carries the
"refuse to link a general channel" / "never un-ignore a linked channel" guards).
What remains worth locking in here: open_questions display numbers are
monotonic and never reused.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def test_display_numbers_are_monotonic(tmp_path, monkeypatch):
    import open_questions as oq
    monkeypatch.setattr(oq, "PATH", str(tmp_path / "oq.parquet"))
    monkeypatch.delenv("AVANTI_GCS_BUCKET", raising=False)

    q1 = oq.append("followup", "first", context={"topic": "t1"})
    q2 = oq.append("followup", "second", context={"topic": "t2"})
    df = oq._load()
    n1 = int(df.loc[df.question_id == q1, "display_number"].iloc[0])
    n2 = int(df.loc[df.question_id == q2, "display_number"].iloc[0])
    assert n2 == n1 + 1

    # Resolve the first; its number must NOT be recycled by the next question.
    oq.resolve(q1, "done")
    q3 = oq.append("followup", "third", context={"topic": "t3"})
    df = oq._load()
    n3 = int(df.loc[df.question_id == q3, "display_number"].iloc[0])
    assert n3 == n2 + 1, f"display number was reused ({n3}); must be monotonic"
    assert n3 != n1
