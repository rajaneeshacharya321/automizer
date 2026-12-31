"""power() must reject bad input before it reaches the SYSTEM task. Run: python test_power.py"""
import subprocess
from unittest import mock

import server

ran = mock.Mock(return_value=subprocess.CompletedProcess([], 0))
with mock.patch.object(server.subprocess, "run", ran), mock.patch("pathlib.Path.write_text"), \
        mock.patch.object(server.automation, "note"):
    for bad in ({"action": "hibernate"}, {"action": "hibernate", "minutes": 1},
                {"action": "hibernate", "minutes": 1441}, {"action": "window", "from": "", "to": ""},
                {"action": "window", "from": "01:00", "to": "01:00"},
                {"action": "window", "from": "25:00", "to": "02:00"}, {"action": "format"}):
        try:
            server.power(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")
    assert not ran.called
    for good in ({"action": "hibernate", "minutes": 60}, {"action": "window", "from": "01:00", "to": "02:00"},
                 {"action": "cancel"}):
        server.power(good)
    assert ran.call_count == 3
print("ok")
