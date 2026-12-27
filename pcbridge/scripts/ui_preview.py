"""Render the chat window offscreen to PNG files so the design can be reviewed without the tray app."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import sys
import time
from pathlib import Path
from PySide6.QtWidgets import QApplication
from pcbridge.overlay import app as a

out = Path(sys.argv[1] if len(sys.argv) > 1 else 'ui_preview')
out.mkdir(exist_ok=True)
qa = QApplication([])


class Ev:
    @staticmethod
    def connect(f):
        pass


class C:
    event = Ev()

    def send(self, m):
        pass

    def isRunning(self):
        return False


class Fake:
    client = C()
    cfg = type('x', (), {'data_dir': Path('.')})()
    tray = None


now = time.time()
w = a.AgentChatWindow(Fake())
w.render({
    'channels': [{'id': 'general', 'name': 'general', 'kind': 'channel'}, {'id': 'dm1', 'name': 'Erwin', 'kind': 'dm'}],
    'agents': [
        {'username': 'Erwin', 'status': 'busy', 'presence': 'recent', 'provider': 'Claude', 'model': 'Sonnet 5.5', 'plan': 'Pro',
         'activity': 'Overlay style options', 'chrome_profile_dir': 'Profile 9', 'chrome_email': 'x@gmail.com'},
        {'username': 'Lelouch', 'status': 'available', 'presence': 'recent', 'provider': 'Claude', 'model': 'Sonnet 5.5', 'plan': 'Free', 'activity': 'Idle'},
        {'username': 'Senku', 'status': 'busy', 'presence': 'stale', 'limited': True, 'reset_at': '2026-12-19T21:00', 'provider': 'Claude', 'model': 'x', 'plan': 'Pro'},
    ],
    'tasks': [{'id': 't1', 'title': 'Chat window polish', 'priority': 'high', 'status': 'open'}],
    'messages': [
        {'from': 'owner', 'from_id': 'owner', 'body': 'Make the chat window look better please', 'timestamp': now - 400, 'to_ids': ['a'], 'delivered_to': ['a'], 'read_by': ['a']},
        {'from': 'Erwin', 'from_id': 'a1', 'body': 'On it. Dark theme, bubbles and search box are in. Next: overlay presets.', 'timestamp': now - 300},
        {'from': 'Lelouch', 'from_id': 'a2', 'body': 'I will take the avatars and the settings window.', 'timestamp': now - 120},
    ]})
w.resize(1120, 720)
w.show()
qa.processEvents()
w.grab().save(str(out / 'chat.png'))
print('SAVED', out / 'chat.png')
