"""Guards the project goal: pcbridge can do everything LocalBridge can.

Every LocalBridge tool must have a pcbridge counterpart, and every option a LocalBridge tool takes must exist on it.
tests/localbridge_tools.py holds the list (copied from LocalBridge's own tool schemas); scripts/live_parity_check.py runs the
same comparison against the server that is really running.
"""
import pytest

from localbridge_tools import EXTRA_OPTIONS, TOOLS, gaps, pcbridge_option
from test_code_system import env  # noqa: F401  (fixture: server with workspace roots and a VS Code bridge folder)

# LocalBridge tool name -> pcbridge tool name (the LocalBridge list is the 37 tools its VS Code extension exposes)
PARITY = {lb: pc for lb, (pc, _) in TOOLS.items()}


@pytest.mark.asyncio
async def test_every_localbridge_tool_has_a_pcbridge_counterpart(env):
    _, _, _, _, server, _ = env
    tools = {t.name: t for t in await server.list_tools()}
    missing = [f"{lb} -> {pc}" for lb, pc in PARITY.items() if pc not in tools]
    assert not missing, f"no counterpart for: {missing}"
    assert len(PARITY) == 37


@pytest.mark.asyncio
async def test_every_localbridge_option_exists_on_the_counterpart(env):
    _, _, _, _, server, _ = env
    tools = {t.name: set(t.input_schema.get("properties", {})) for t in await server.list_tools()}
    assert gaps(tools) == []


def test_the_gap_checker_notices_what_is_missing():
    full = {}
    for lb, (pc, options) in TOOLS.items():
        full.setdefault(pc, set()).update(pcbridge_option(lb, o) for o in options)
        full[pc] |= EXTRA_OPTIONS.get(pc, set())
    assert gaps(full) == []                                   # a server that has everything: no gaps
    full["fs_search"].discard("regex")
    assert gaps(full) == ["search_file.isRegex: 'fs_search' has no option 'regex'"]
    del full["fs_rmdir"]
    assert "delete_directory: no tool 'fs_rmdir'" in gaps(full)


@pytest.mark.asyncio
async def test_counterparts_accept_the_options_localbridge_has(env):
    _, _, _, _, server, _ = env
    tools = {t.name: set(t.input_schema.get("properties", {})) for t in await server.list_tools()}
    assert {"offset", "limit"} <= tools["fs_read"]                                   # read_file
    assert {"old_string", "new_string", "replace_all"} <= tools["fs_edit"]           # edit_file
    assert {"query", "path", "include", "regex", "case_sensitive", "max_results"} <= tools["fs_search"]   # search_file
    assert {"pattern", "path", "max_results"} <= tools["fs_list"]                    # glob_files
    assert "staged" in tools["git_diff"] and "path" in tools["git_diff"]             # git_diff + git_staged_diff
    assert {"command", "cwd", "shell"} <= tools["start_process"] and {"command", "cwd", "shell"} <= tools["run_command"]
    assert {"command", "cwd"} <= tools["run_tests"]                                  # run_tests (custom test command)
    assert {"process_id", "max_lines", "max_bytes"} <= tools["read_process_output"]
    assert {"process_id", "max_lines"} <= tools["read_terminal"]
    assert {"process_id", "force"} <= tools["stop_process"]
    assert {"path", "errors_only", "warnings_only"} <= tools["get_diagnostics"]
    assert {"path", "line", "character"} <= tools["lsp_hover"]
