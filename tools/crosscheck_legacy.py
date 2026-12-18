"""Cross-check the engine's standard-library OLE and .msg readers against independent parsers.

Not part of the workflow or its tests: the engine never needs these packages. Run with uv so
nothing is installed into the project:

    uv run --no-project --with olefile --with extract-msg python tools/crosscheck_legacy.py

Compares every stream of the Office-made fixtures byte for byte with olefile, and the
synthetic .msg fixture's subject, sender, date, body and attachments with extract-msg.
Exits non-zero on any mismatch.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(REPO / ".archon" / "workflows" / "ehs" / ".shared"))
sys.path.insert(0, str(REPO / "tests"))

import cfb  # noqa: E402
import extract_msg  # noqa: E402
import olefile  # noqa: E402
from ehs import legacy  # noqa: E402

failures = 0


def check(label: str, ok: bool) -> None:
    global failures
    print(("ok   " if ok else "FAIL ") + label)
    failures += not ok


for path in sorted((REPO / "tests" / "fixtures" / "legacy").iterdir()):
    mine = legacy.open_ole(path.read_bytes())
    ref = olefile.OleFileIO(str(path))
    for stream in ref.listdir():
        name = "/".join(stream)
        check(f"{path.name}: {name.encode('unicode_escape').decode()}", ref.openstream(stream).read() == mine.read(name))
    ref.close()

with tempfile.TemporaryDirectory() as tmp:
    target = Path(tmp) / "fixture.msg"
    target.write_bytes(cfb.msg("Visitor orientation sign-in form", "Every visitor shall sign in.", (2024, 6, 3, 13, 30),
                               "Pat Example", "EHS Team", [("form.docx", b"PK fake docx bytes"), ("big.bin", b"x" * 5000)],
                               embedded_subject="FW: visitor badge question"))
    ref = extract_msg.openMsg(str(target))
    mine = legacy.parse_msg(legacy.open_ole(target.read_bytes()))
    check("msg subject", ref.subject == mine.headers["Subject"])
    check("msg sender", ref.sender == mine.headers["From"])
    check("msg date", ref.date is not None and ref.date.timestamp() == legacy.clock.parsedate_to_datetime(mine.headers["Date"]).timestamp())
    check("msg body", ref.body == mine.body)
    ref_attachments = [(a.longFilename, a.data) for a in ref.attachments if isinstance(a.data, bytes)]
    mine_attachments = [(n, b) for n, b, _ in mine.attachments if b is not None]
    check("msg by-value attachments", ref_attachments == mine_attachments)
    check("msg embedded message subject", [m.headers["Subject"] for _, m in mine.embedded] == ["FW: visitor badge question"])
    ref.close()

print(f"{failures} mismatches")
sys.exit(1 if failures else 0)
