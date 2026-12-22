"""set-host --ngrok must replace an existing [tunnel] table however its header is written."""
import tomllib

import pytest

from pcbridge import admin


@pytest.mark.parametrize("header", ["[tunnel]", "[tunnel]   ", "[tunnel]  # ngrok", "  [tunnel]"])
def test_tunnel_table_is_replaced_not_repeated(header):
    text = f'[server]\nsecret = "x"\n\n{header}\ncommand = ["old"]\n\n[shell]\nenabled = false\n'
    data = tomllib.loads(admin.set_tunnel_command(text, ["new"]))
    assert data["tunnel"] == {"command": ["new"]}
    assert data["shell"] == {"enabled": False} and data["server"] == {"secret": "x"}
