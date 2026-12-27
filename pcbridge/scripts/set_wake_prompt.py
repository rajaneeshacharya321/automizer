"""Put the wake prompt for one agent on the clipboard: python scripts/set_wake_prompt.py <username>"""
import re
import subprocess
import sys
from pathlib import Path

src = (Path(__file__).parent / "wake_six.py").read_text(encoding="utf-8")
match = re.search(r"PROMPT = \((.*?)\n\)\n", src, re.S)
prompt = eval("(" + match.group(1) + ")")
text = prompt.replace("{agent}", sys.argv[1])
subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
               input=text.encode("utf-8"), check=True)
print("clipboard set for", sys.argv[1], len(text), "characters")
