import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import tempfile
from pathlib import Path
from PySide6.QtWidgets import QApplication
from pcbridge.overlay import app as a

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


w = a.AgentChatWindow(Fake())
w.render({'channels': [{'id': 'general', 'name': 'general', 'kind': 'channel'}],
          'agents': [{'username': 'Levi', 'status': 'busy', 'presence': 'fresh', 'provider': 'Claude', 'model': 'x', 'plan': 'Pro'}],
          'tasks': [],
          'messages': [{'from': 'owner', 'from_id': 'owner', 'body': 'hello <b>x</b>', 'timestamp': 1766100000},
                       {'from': 'Levi', 'from_id': 'a1', 'body': 'hi owner', 'timestamp': 1766100100}]})
print('RENDER OK', len(w.messages.toPlainText()))
assert 'online of 1' in w.header.text(), w.header.text()
w.search.setText('hi owner')
txt = w.messages.toPlainText()
assert 'hi owner' in txt and 'hello' not in txt, txt
w.search.setText('')
assert 'hello' in w.messages.toPlainText()
print('SEARCH OK')
c = a.Canvas(a.Settings(Path(tempfile.mkdtemp()) / 'o.json'))
for style in ('classic', 'pulse', 'dot'):
    c.s.set('ring_style', style)
    c.add_ring(100, 100)
    c.show_toast('t')
    c.touch_glow()
    c.repaint()
print('CANVAS OK')

mc = w.mention_completer
mc.setCompletionPrefix('hi @xy')
assert mc.completionCount() == 0, mc.completionCount()        # nobody starts with xy
mc.setCompletionPrefix('hi @lev')
assert mc.completionCount() == 1, mc.completionCount()        # Levi, case-insensitive
w.compose.setText('hi @lev')
assert mc.pathFromIndex(mc.completionModel().index(0, 0)) == 'hi @Levi ', 'mention insert'
mc.setCompletionPrefix('no mention here')
assert mc.completionCount() == 0
print('MENTION OK')


w.render({'channels': [{'id': 'general', 'name': 'general', 'kind': 'channel'},
                       {'id': 'r1', 'name': 'reviews', 'kind': 'channel'},
                       {'id': 'd1', 'name': 'DM: Levi', 'kind': 'dm'}],
          'agents': [], 'tasks': [], 'messages': [], 'unread': {'r1': 3}})
assert w.channels.count() == 3 and 'reviews  (3)' in w.channels.itemText(1), [w.channels.itemText(i) for i in range(w.channels.count())]
w.channel_filter.setText('lev')
names = [w.channels.itemText(i) for i in range(w.channels.count())]
assert names == ['# general', '✉ DM: Levi'], names      # open channel (general) stays, reviews filtered out
w.channel_filter.setText('')
assert w.channels.count() == 3
print('CHANNEL FILTER OK')
