from pcbridge import admin


def test_damaged_audit_lines_are_shown_not_crashed_on(tmp_path):
    log = tmp_path / "audit.jsonl"
    log.write_text('5\n[1, 2]\nnull\n{"event": "ok"}\n', encoding="utf-8")
    rows = admin.read_audit(log)
    assert rows[:3] == ["5", "[1, 2]", "null"] and "ok" in rows[3]


def test_asking_for_no_lines_gives_none(tmp_path):
    log = tmp_path / "audit.jsonl"
    log.write_text('{"event": "ok"}\n', encoding="utf-8")
    assert admin.read_audit(log, 0) == []
