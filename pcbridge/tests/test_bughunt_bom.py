"""Windows editors and PowerShell 5 save UTF-8 with a byte order mark; settings files must still load."""
from pcbridge import config, limit_switch as ls


def test_config_with_bom_loads(tmp_path):
    path = tmp_path / "pcbridge.toml"
    data = (tmp_path / "data").as_posix()
    path.write_text(f'data_dir = "{data}"\n[server]\nport = 9999\n', encoding="utf-8-sig")
    assert config.load(path).server.port == 9999


def test_never_open_list_survives_a_bom(tmp_path):
    switch = ls.LimitSwitch(tmp_path)
    switch.path.parent.mkdir(parents=True)
    switch.path.write_text('{"excluded_profiles": ["Default"], "auto_open": false}', encoding="utf-8-sig")
    assert switch.excluded == ["Default"]
    assert switch.enabled is False
