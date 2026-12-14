"""The 37 tools LocalBridge's VS Code extension publishes, with the options each one takes, and the pcbridge tool that does the same job.

The option lists are copied from the tool schemas LocalBridge itself reports (checked 2026-12-06), so "pcbridge can do everything
LocalBridge can" is something a test can prove, not just a claim. Used by tests/test_parity.py (in-process server) and by
scripts/live_parity_check.py (the server that is really running).
"""
import re

# LocalBridge tool -> (pcbridge tool, every option LocalBridge's tool takes)
TOOLS: dict[str, tuple[str, list[str]]] = {
    "apply_patch": ("fs_patch", ["patch_text"]),
    "create_directory": ("fs_mkdir", ["path"]),
    "create_file": ("fs_write", ["content", "path"]),
    "delete_directory": ("fs_rmdir", ["path"]),
    "delete_file": ("fs_delete", ["path"]),
    "edit_file": ("fs_edit", ["new_string", "old_string", "path", "replace_all"]),
    "get_active_editor": ("get_active_editor", []),
    "get_diagnostics": ("get_diagnostics", ["errorsOnly", "file", "warningsOnly"]),
    "get_environment": ("get_environment", []),
    "get_project_context": ("get_project_context", []),
    "get_workspace_info": ("get_workspace_info", []),
    "git_branch": ("git_branch", []),
    "git_diff": ("git_diff", ["path"]),
    "git_log": ("git_log", ["maxCount"]),
    "git_show": ("git_show", ["revision"]),
    "git_staged_diff": ("git_diff", ["path"]),                 # pcbridge: git_diff(staged=true), see EXTRA_OPTIONS
    "git_status": ("git_status", []),
    "glob_files": ("fs_list", ["maxResults", "path", "pattern"]),
    "http_request": ("http_request", ["body", "headers", "method", "timeout_ms", "url"]),
    "list_local_servers": ("list_local_servers", []),
    "list_processes": ("list_processes", []),
    "lsp_document_symbols": ("file_symbols", ["path"]),
    "lsp_find_references": ("lsp_find_references", ["character", "line", "path"]),
    "lsp_go_to_definition": ("lsp_go_to_definition", ["character", "line", "path"]),
    "lsp_hover": ("lsp_hover", ["character", "line", "path"]),
    "read_file": ("fs_read", ["limit", "offset", "path"]),
    "read_process_output": ("read_process_output", ["maxBytes", "maxLines", "processId"]),
    "read_terminal": ("read_terminal", ["maxLines", "processId"]),
    "run_command": ("run_command", ["command", "cwd", "shell", "timeout_ms"]),
    "run_tests": ("run_tests", ["command", "cwd", "test", "timeout_ms"]),
    "search_file": ("fs_search", ["caseSensitive", "include", "isRegex", "maxResults", "path", "query"]),
    "send_process_input": ("send_process_input", ["input", "processId"]),
    "start_process": ("start_process", ["command", "cwd", "shell"]),
    "stop_process": ("stop_process", ["force", "processId"]),
    "undo_edit": ("fs_undo", ["path"]),
    "update_project_context": ("update_project_context", ["activeTask", "architectureNotes", "conventions", "currentObjective",
                                                           "knownIssues", "projectSummary", "taskStatus", "todos"]),
    "write_file": ("fs_write", ["content", "path"]),
}

# (LocalBridge tool, LocalBridge option) -> pcbridge option, where it is not just the snake_case of the same word
RENAMED = {
    ("get_diagnostics", "file"): "path",
    ("search_file", "isRegex"): "regex",
    ("run_command", "timeout_ms"): "timeout_s",          # seconds instead of milliseconds
    ("run_tests", "test"): "script",
    ("run_tests", "timeout_ms"): "timeout_s",
    ("send_process_input", "input"): "text",
}

# options pcbridge needs on top so one tool can stand in for two LocalBridge tools
EXTRA_OPTIONS = {"git_diff": {"staged"}}                  # git_staged_diff


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def pcbridge_option(lb_tool: str, option: str) -> str:
    return RENAMED.get((lb_tool, option), snake(option))


def gaps(pc_tools: dict[str, set[str]]) -> list[str]:
    """What LocalBridge has that pcbridge lacks. pc_tools: pcbridge tool name -> its option names. Empty list = full parity."""
    out = []
    for lb, (pc, options) in TOOLS.items():
        if pc not in pc_tools:
            out.append(f"{lb}: no tool '{pc}'")
            continue
        for opt in options:
            want = pcbridge_option(lb, opt)
            if want not in pc_tools[pc]:
                out.append(f"{lb}.{opt}: '{pc}' has no option '{want}'")
        if lb == "git_staged_diff":
            out += [f"{lb}: '{pc}' has no option '{o}'" for o in sorted(EXTRA_OPTIONS[pc]) if o not in pc_tools[pc]]
    return out
