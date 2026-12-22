"""walk/search must not leave the workspace through a folder junction or link."""
import os
from types import SimpleNamespace

import pytest

from pcbridge.workspace import Workspace


def make_link(target, link):
    try:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except OSError:
        pytest.skip("cannot create a folder link here")


@pytest.fixture
def setup(tmp_path):
    root, outside, data = tmp_path / "root", tmp_path / "outside", tmp_path / "root" / "data"
    for folder in (root, outside, data):
        folder.mkdir()
    (root / "inside.txt").write_text("needle inside", encoding="utf-8")
    (outside / "out.txt").write_text("needle outside", encoding="utf-8")
    (data / "audit.txt").write_text("needle private", encoding="utf-8")
    cfg = SimpleNamespace(data_dir=data, workspace=SimpleNamespace(
        roots=[str(root)], blocked_files=[".env"], skip_dirs=[], max_read_chars=1000))
    return Workspace(cfg), root, outside, data


def test_search_does_not_follow_a_link_out_of_the_workspace(setup):
    ws, root, outside, _ = setup
    make_link(outside, root / "escape")
    hits = ws.search(root, "needle")
    assert len(hits) == 1 and "inside" in hits[0]


def test_search_does_not_reach_private_data_through_a_link(setup):
    ws, root, _, data = setup
    make_link(data, root / "peek")
    hits = ws.search(root, "needle")
    assert len(hits) == 1 and "inside" in hits[0]


def test_delete_count_ignores_files_behind_a_link(setup):
    ws, root, outside, _ = setup
    victim = root / "victim"
    victim.mkdir()
    (victim / "own.txt").write_text("x", encoding="utf-8")
    make_link(outside, victim / "escape")
    assert ws.check_removable(str(victim), victim) == 1


def test_link_that_stays_inside_the_workspace_is_still_searched(setup):
    ws, root, _, _ = setup
    (root / "real").mkdir()
    (root / "real" / "a.txt").write_text("needle real", encoding="utf-8")
    make_link(root / "real", root / "alias")
    assert any("alias" in hit for hit in ws.search(root, "needle"))
