import sys

from pcbridge.launcher import ChildProcess


class Quick(ChildProcess):
    def _command(self, **_):
        return [sys.executable, "-c", "pass"]


def test_restarting_an_exited_child_closes_its_old_log(tmp_path):
    child = Quick(tmp_path, tmp_path / "x.log")
    child.start()
    child.proc.wait(20)
    old = child._log
    child.start()
    assert old.closed and not child._log.closed
    child.proc.wait(20)
    child.stop()
