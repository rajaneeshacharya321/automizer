"""Point Automizer at another ngrok account. You type the domain and token here; neither goes into a chat.
The token is kept in its own ngrok config file, so the default ngrok setup stays as it is."""
import getpass
import os
import shutil
import subprocess
from pathlib import Path

from pcbridge import admin, config

HERE = Path(__file__).resolve().parent
TOML = HERE / "pcbridge.toml"
NGROK_DIR = Path(os.environ["LOCALAPPDATA"]) / "ngrok"

host = admin._checked_host(input("New ngrok domain (Domains page): ").strip())
token = getpass.getpass("New authtoken (stays hidden; right-click to paste, then Enter): ").strip()
if not token or " " in token:
    raise SystemExit("That does not look like a token (paste only the token itself).")

NGROK_DIR.mkdir(parents=True, exist_ok=True)
own = NGROK_DIR / "automizer.yml"
subprocess.run(["ngrok", "config", "add-authtoken", token, "--config", str(own)], check=True)

shutil.copy2(TOML, NGROK_DIR / "pcbridge.toml.before-switch")     # outside the repository: it holds the secret
cfg = config.load(TOML)
text = admin.set_public_host(TOML.read_text(encoding="utf-8"), host)
text = admin.set_tunnel_command(text, ["ngrok", "http", f"--url={host}", f"--config={own}", str(cfg.server.port)])
TOML.write_text(text, encoding="utf-8")

print("\nDone. Now restart Automizer from the tray, then add this address as the connector in Claude.")
print("It is a password: do not paste it into a chat.\n")
print(config.connector_url(config.load(TOML)))
