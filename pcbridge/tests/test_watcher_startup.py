"""The PC server is the sole owner of the automatic Continue watcher."""
import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def watcher_start_calls(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr == "start_watcher":
            calls.append(ast.unparse(node.func))
    return calls


def test_only_pcbridge_server_starts_the_automation_watcher():
    pc_server = ROOT / "pcbridge" / "server.py"
    phone_server = ROOT.parent / "phone-app" / "server.py"

    assert watcher_start_calls(pc_server) == ["automation.start_watcher"]
    assert watcher_start_calls(phone_server) == []
