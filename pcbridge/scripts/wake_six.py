"""One-off: wake only the six named agents (Rajaneesh-7, -8, -13, -013, Zacian, Zamazenta) using the wake_all engine."""
import subprocess
import sys
import time

from pcbridge import wake_all

ROWS = [
    ("Rajaneesh-7", "Profile 9"),
    ("Rajaneesh-8", "Profile 10"),
    ("Rajaneesh-13", "Profile 12"),
    ("Rajaneesh-013", "Profile 13"),
    ("Zacian", "Profile 14"),
    ("Zamazenta", "Profile 15"),
]

PROMPT = (
    "Continue the CMAT project through Automizer (your Automizer tools). "
    "There are no passwords any more: call agent_login with the username {agent} only, and use that same username every session. "
    "Then call agent_profile, agent_inbox and agent_roster, set your status with agent_set_status (busy while working), "
    "and claim work with agent_task_claim. The project is in C:\\Users\\alexis\\Downloads\\CMAT: read docs/HANDOVER.md first, "
    "then write files early and in small parts. Do not ask permission to continue: keep working through the task queue "
    "until your usage limit hits. When it hits, set your status to limited with reset_at if the provider shows a reset time. "
    "Other agents have uncommitted edits in shared files, so stage only your own files by path and never push."
)


def set_clipboard(text):
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
        input=text.encode("utf-8"), check=True,
    )


agents = [{"username": n, "provider": "Claude", "chrome_profile_dir": d, "chrome_profile_name": d} for n, d in ROWS]
targets, skipped = wake_all.plan_wake(agents)
print("targets:", [t["username"] for t in targets], "skipped:", skipped, flush=True)
results = []
ops = wake_all.WindowsOps(set_clipboard)
for wait in wake_all.wake_steps(targets, PROMPT, ops, results):
    time.sleep(wait)
print(wake_all.summary(results), flush=True)
sys.exit(0)
