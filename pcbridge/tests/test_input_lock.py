from pcbridge import input_lock, wake_all


def test_only_one_holder_at_a_time(tmp_path):
    path = tmp_path / "input.lock"
    with input_lock.held(path) as first:
        with input_lock.held(path) as second:
            assert first and not second
    with input_lock.held(path) as again:
        assert again


def test_a_wake_run_reports_busy_and_touches_nothing(tmp_path):
    path = tmp_path / "input.lock"

    class Ops:                                  # no methods at all: anything it tried would fail the test
        lock = staticmethod(lambda: input_lock.held(path))

    results = []
    with input_lock.held(path):
        list(wake_all.wake_steps([dict(username="Ann", profile_dir="P", url="u")], "Hi", Ops(), results))
    assert results == [("Ann", input_lock.BUSY)]


def test_the_lock_is_freed_when_a_run_is_abandoned(tmp_path):
    path = tmp_path / "input.lock"

    class Ops:
        lock = staticmethod(lambda: input_lock.held(path))

        def chrome_windows(self):
            return set()

        def launch(self, profile, url):
            pass

    steps = wake_all.wake_steps([dict(username="Ann", profile_dir="P", url="u")], "Hi", Ops(), [])
    next(steps)
    with input_lock.held(path) as free:
        assert not free
    steps.close()
    with input_lock.held(path) as free:
        assert free
