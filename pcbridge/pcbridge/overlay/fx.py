"""Overlay painters: aurora edge light, agent status bar and the gliding agent cursor.

Pure drawing code: no timers, no settings, no state of their own. Canvas (app.py) owns the state and calls these
with a QPainter that is already drawing on the click-through overlay window.

All "level"/"appear" arguments are 0..1 envelopes (fade in/out already applied by the caller).
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QFontMetrics, QLinearGradient, QPainterPath,
                           QPen, QRadialGradient)

STATE_COLORS = {"blocked": (255, 190, 70), "error": (255, 100, 100), "panic": (255, 70, 70)}
STATE_WORDS = {"run": "WORKING", "blocked": "BLOCKED", "error": "ERROR", "panic": "STOPPED"}
FRAME_RADIUS = 24.0


def rgba(color, alpha) -> QColor:
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def companion(color) -> QColor:
    """Second aurora colour: the accent with its hue nudged, so the light has depth instead of one flat tone."""
    h, s, l, _a = QColor(color).getHslF()
    if h < 0 or s < 0.2:                       # white/grey accent: pair it with a soft violet
        return QColor(150, 120, 255)
    return QColor.fromHslF((h + 0.13) % 1.0, min(1.0, s), min(0.78, l * 1.08 + 0.04))


def luminance(c: QColor) -> float:
    return (c.red() * 299 + c.green() * 587 + c.blue() * 114) / 1000


def frame_path(w, h, radius=FRAME_RADIUS, inset=1.0) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(QRectF(inset, inset, w - 2 * inset, h - 2 * inset), radius, radius)
    return path


# ---- control frame: a SOLID bezel round the screen with the status tab built into its edge ---------
def band_path(w, h, t, radius=20.0) -> QPainterPath:
    outer = QPainterPath()
    outer.addRect(QRectF(0, 0, w, h))
    inner = QPainterPath()
    inner.addRoundedRect(QRectF(t, t, w - 2 * t, h - 2 * t), radius, radius)
    return outer.subtracted(inner)


def tab_path(cx, tw, th, t, h, bottom=False, r=12.0) -> QPainterPath:
    """Notch hanging from the top (or rising from the bottom) frame edge, with concave fillets into the band."""
    x0, x1 = cx - tw / 2.0, cx + tw / 2.0

    def Y(y):
        return h - y if bottom else y
    path = QPainterPath()
    path.moveTo(x0 - r, Y(0))
    path.lineTo(x1 + r, Y(0))
    path.lineTo(x1 + r, Y(t))
    path.quadTo(x1, Y(t), x1, Y(t + r))
    path.lineTo(x1, Y(th - r))
    path.quadTo(x1, Y(th), x1 - r, Y(th))
    path.lineTo(x0 + r, Y(th))
    path.quadTo(x0, Y(th), x0, Y(th - r))
    path.lineTo(x0, Y(t + r))
    path.quadTo(x0, Y(t), x0 - r, Y(t))
    path.closeSubpath()
    return path


def paint_bezel(p, w, h, now, col, level, t, speed, hud, pos="top", show_tab=True):
    """Solid frame, marching light inside the band, one tick per action along the inner edge, and the agent's
    name / action / timer / step count in a tab that is part of the frame. Panic = red/black hazard stripes.
    Returns the tab rect (or None)."""
    if level <= 0.01:
        return None
    state = hud.get("state", "run")
    ac = QColor(*STATE_COLORS[state]) if state in STATE_COLORS else QColor(col)
    t = max(5.0, float(t))
    bottom = pos == "bottom"
    band = band_path(w, h, t)
    shape = QPainterPath(band)
    tabp, rect = QPainterPath(), None
    fg = QColor(14, 16, 24) if luminance(ac) > 150 else QColor(255, 255, 255)

    name = str(hud.get("name") or "Claude").upper()
    action = str(hud.get("action") or "")
    steps = int(hud.get("steps") or 0)
    secs = max(0, int(now - (hud.get("t0") or now)))
    clock = f"{secs // 60:02d}:{secs % 60:02d}"
    if show_tab and action:
        f_name = QFont("Segoe UI", 8, QFont.Bold)
        f_name.setLetterSpacing(QFont.AbsoluteSpacing, 1.4)
        f_act = QFont("Segoe UI", 10, QFont.DemiBold)
        f_clock = QFont("Consolas", 10, QFont.DemiBold)
        fm_n, fm_a, fm_c = QFontMetrics(f_name), QFontMetrics(f_act), QFontMetrics(f_clock)
        status = STATE_WORDS.get(state, "WORKING")
        name_txt = f"{name} \u00b7 {status}"
        act_txt = fm_a.elidedText(action, Qt.ElideRight, 320)
        step_txt = f"#{steps}"
        pad, gap = 20.0, 14.0
        widths = (12.0, fm_n.horizontalAdvance(name_txt) + 6, 1.0, fm_a.horizontalAdvance(act_txt) + 2, 1.0,
                  fm_c.horizontalAdvance(clock) + 2, fm_c.horizontalAdvance(step_txt) + 2)
        tw = pad * 2 + sum(widths) + gap * (len(widths) - 1)
        th = t + 31.0
        tabp = tab_path(w / 2.0, tw, th, t, h, bottom)
        shape = shape.united(tabp)
        rect = QRectF(w / 2.0 - tw / 2.0, h - th if bottom else 0.0, tw, th)

    p.save()
    p.setPen(Qt.NoPen)
    p.fillPath(shape, rgba(ac, 255 * min(1.0, level)))
    if state == "panic":                                   # hazard stripes
        p.save()
        p.setClipPath(shape)
        p.fillPath(shape, QColor(20, 6, 6, int(255 * level)))
        p.setPen(QPen(rgba(QColor(255, 70, 70), 255 * level), 16))
        off = (now * 40.0) % 64.0
        for x in range(-int(h) - 64, int(w) + 64, 64):
            p.drawLine(QPointF(x + off, 0), QPointF(x + off + h, h))
        p.restore()
        p.fillPath(tabp, QColor(20, 6, 6, int(255 * level)))
    clear = band.subtracted(tabp) if rect is not None else band
    p.save()                                               # light marching round the band = "agent at work"
    p.setClipPath(clear)
    pen = QPen(rgba(QColor(255, 255, 255), 80 * level), t * 0.42)
    pen.setDashPattern([1.2, 2.8])
    pen.setDashOffset(-now * 14.0 * speed)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    mid = QPainterPath()
    mid.addRoundedRect(QRectF(t / 2.0, t / 2.0, w - t, h - t), max(2.0, 20.0 - t / 2.0), max(2.0, 20.0 - t / 2.0))
    p.drawPath(mid)
    p.setPen(QPen(QColor(0, 0, 0, int(70 * level)), 2.0))  # dark seam where the band meets the screen
    inner = QPainterPath()
    inner.addRoundedRect(QRectF(t, t, w - 2 * t, h - 2 * t), 20.0, 20.0)
    p.drawPath(inner)
    p.restore()

    if steps > 0:                                          # one tick per action this session, newest brightest
        cap = max(1, int((w - 120) / 10))
        n = min(steps, cap)
        ty = t if bottom else h - t - 9
        p.setPen(Qt.NoPen)
        for j in range(n):
            a = 90 + 165 * (j / max(1, n - 1))
            p.setBrush(rgba(QColor(255, 255, 255) if j == n - 1 else ac, a * level))
            p.drawRect(QRectF(60 + j * 10, ty, 3, 9))

    if rect is not None:
        f_name = QFont("Segoe UI", 8, QFont.Bold)
        f_name.setLetterSpacing(QFont.AbsoluteSpacing, 1.4)
        f_act = QFont("Segoe UI", 10, QFont.DemiBold)
        f_clock = QFont("Consolas", 10, QFont.DemiBold)
        cy = (h - (t + 15.0)) if bottom else (t + 15.0)
        x = rect.left() + pad
        phase = (now * 1.1) % 1.0                          # pulsing dot
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(rgba(fg, 150 * (1 - phase) * level), 1.4))
        p.drawEllipse(QPointF(x + 5, cy), 4 + 6 * phase, 4 + 6 * phase)
        p.setPen(Qt.NoPen)
        p.setBrush(rgba(fg, 255 * level))
        p.drawEllipse(QPointF(x + 5, cy), 4.2, 4.2)
        x += widths[0] + gap
        items = ((f_name, name_txt, widths[1], 215), (None, None, widths[2], 0), (f_act, act_txt, widths[3], 255),
                 (None, None, widths[4], 0), (f_clock, clock, widths[5], 255), (f_clock, step_txt, widths[6], 150))
        for font, txt, wd, a in items:
            if font is None:
                p.setPen(QPen(rgba(fg, 70 * level), 1))
                p.drawLine(QPointF(x, cy - 7), QPointF(x, cy + 7))
            else:
                p.setFont(font)
                p.setPen(rgba(fg, a * level))
                p.drawText(QRectF(x, cy - 12, wd + 4, 24), Qt.AlignVCenter | Qt.AlignLeft, txt)
            x += wd + gap
    p.restore()
    return rect


# ---- aurora: soft bloom hugging the screen edge + two light streaks circling it ---------------
def paint_aurora(p, w, h, now, col, level, thickness, speed=1.0):
    """level 0..1 (fade * breathing * intensity); thickness = how far the bloom reaches into the screen."""
    if level <= 0.01:
        return
    path = frame_path(w, h)
    second = companion(col)
    t = max(14.0, float(thickness))
    p.save()
    p.setBrush(Qt.NoBrush)
    # 1) bloom: wide faint strokes down to a narrow bright one; half of each stroke is off screen, so the
    #    visible depth is about `thickness`
    layers = 11
    for i in range(layers):
        k = i / (layers - 1)
        width = 2.0 + 2.0 * t * (1.0 - k) ** 1.7
        p.setPen(QPen(rgba(col, 255 * level * (0.03 + 0.26 * k ** 2.2)), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    # 2) two streaks of light travelling round the frame (conical gradient turning about the screen centre)
    cg = QConicalGradient(QPointF(w / 2.0, h / 2.0), (now * 64.0 * speed) % 360.0)
    for pos, c, a in ((0.00, col, 0), (0.08, col, 110), (0.14, second, 255), (0.145, second, 0),
                      (0.50, col, 0), (0.56, second, 90), (0.60, col, 200), (0.605, col, 0), (1.00, col, 0)):
        cg.setColorAt(pos, rgba(c, a))
    brush = QBrush(cg)
    for width, op in ((t * 1.1, 0.16), (t * 0.5, 0.34), (max(4.0, t * 0.16), 0.9), (2.4, 1.0)):
        p.setOpacity(max(0.0, min(1.0, op * level)))
        p.setPen(QPen(brush, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    # 3) crisp rim just inside the edge
    p.setOpacity(1.0)
    p.setPen(QPen(rgba(QColor(col).lighter(140), 255 * level * 0.5), 1.4))
    p.drawPath(frame_path(w, h, FRAME_RADIUS - 2, 3.0))
    p.restore()


# ---- agent status bar: who is working, on what, for how long ---------------------------------------
def paint_hud(p, w, h, now, hud, col, pos="top", appear=1.0, opacity=0.88):
    """Returns (pill rect, extra height used by the history chips) so the caller can keep other labels clear of it.

    hud: {"name", "action", "steps", "t0", "state": run|blocked|error|panic, "recent": [(label, stamp), ...]}"""
    state = hud.get("state", "run")
    ac = QColor(*STATE_COLORS[state]) if state in STATE_COLORS else QColor(col)
    name = str(hud.get("name") or "Claude").upper()
    action = str(hud.get("action") or "Working")
    steps = int(hud.get("steps") or 0)
    secs = max(0, int(now - (hud.get("t0") or now)))
    clock = f"{secs // 60:02d}:{secs % 60:02d}"

    f_tag = QFont("Segoe UI", 7, QFont.Bold)
    f_tag.setLetterSpacing(QFont.AbsoluteSpacing, 1.4)
    f_act = QFont("Segoe UI", 11, QFont.DemiBold)
    f_clock = QFont("Consolas", 12, QFont.DemiBold)
    f_step = QFont("Segoe UI", 7, QFont.Bold)
    f_step.setLetterSpacing(QFont.AbsoluteSpacing, 1.2)
    fm_tag, fm_act, fm_clock, fm_step = (QFontMetrics(f) for f in (f_tag, f_act, f_clock, f_step))

    tag = f"{name}  \u00b7  {STATE_WORDS.get(state, 'WORKING')}"
    action = fm_act.elidedText(action, Qt.ElideRight, 380)
    step_txt = f"STEP {steps}"
    text_w = max(fm_tag.horizontalAdvance(tag) + 6, fm_act.horizontalAdvance(action), 90)
    right_w = max(fm_clock.horizontalAdvance(clock), fm_step.horizontalAdvance(step_txt) + 6)
    pad, orb, ph = 18.0, 26.0, 54.0
    pw = pad + orb + 10 + text_w + 22 + right_w + pad
    slide = (1.0 - appear) * 16.0
    y0 = (20.0 - slide) if pos == "top" else (h - 20.0 - ph + slide)
    x0 = (w - pw) / 2.0
    rect = QRectF(x0, y0, pw, ph)

    p.save()
    p.setOpacity(max(0.0, min(1.0, appear)))
    p.setPen(Qt.NoPen)
    for i in range(5):                                   # soft drop shadow
        grow = 2 + i * 3.5
        p.setBrush(QColor(0, 0, 0, 20 - i * 3))
        p.drawRoundedRect(rect.adjusted(-grow, -grow + 4, grow, grow + 4), ph / 2 + grow, ph / 2 + grow)
    body = QPainterPath()
    body.addRoundedRect(rect, ph / 2, ph / 2)
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    base = int(240 * max(0.2, min(1.0, opacity)))
    g.setColorAt(0, QColor(34, 38, 52, base))
    g.setColorAt(1, QColor(15, 17, 25, base))
    p.fillPath(body, QBrush(g))

    p.save()                                             # light sweeping along the bottom edge = "busy"
    p.setClipPath(body)
    sweep_w = pw * 0.35
    sx = x0 - sweep_w + ((now * 0.55) % 1.0) * (pw + sweep_w)
    sg = QLinearGradient(sx, 0, sx + sweep_w, 0)
    sg.setColorAt(0, rgba(ac, 0))
    sg.setColorAt(0.5, rgba(ac, 210))
    sg.setColorAt(1, rgba(ac, 0))
    p.fillRect(QRectF(sx, rect.bottom() - 3, sweep_w, 3), QBrush(sg))
    p.restore()

    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(rgba(ac, 110), 1.2))
    p.drawPath(body)
    p.setPen(QPen(QColor(255, 255, 255, 26), 1))
    p.drawRoundedRect(rect.adjusted(1.4, 1.4, -1.4, -1.4), ph / 2 - 1.4, ph / 2 - 1.4)

    cx, cy = x0 + pad + orb / 2, y0 + ph / 2             # pulsing orb
    phase = (now * (2.4 if state == "error" else 1.1)) % 1.0
    p.setPen(QPen(rgba(ac, 150 * (1 - phase)), 1.6))
    p.drawEllipse(QPointF(cx, cy), 8 + 9 * phase, 8 + 9 * phase)
    rg = QRadialGradient(QPointF(cx - 2.5, cy - 3), 11)
    rg.setColorAt(0, ac.lighter(170))
    rg.setColorAt(0.55, ac)
    rg.setColorAt(1, ac.darker(190))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(rg))
    p.drawEllipse(QPointF(cx, cy), 8.5, 8.5)

    tx = x0 + pad + orb + 10
    p.setFont(f_tag)
    p.setPen(rgba(ac.lighter(130), 235))
    p.drawText(QPointF(tx, y0 + 21), tag)
    p.setFont(f_act)
    p.setPen(QColor(244, 246, 252, 250))
    p.drawText(QPointF(tx, y0 + 40), action)
    dx = tx + text_w + 11
    p.setPen(QPen(QColor(255, 255, 255, 40), 1))
    p.drawLine(QPointF(dx, y0 + 13), QPointF(dx, y0 + ph - 13))
    rx = dx + 11
    p.setFont(f_clock)
    p.setPen(QColor(244, 246, 252, 245))
    p.drawText(QPointF(rx, y0 + 27), clock)
    p.setFont(f_step)
    p.setPen(QColor(150, 160, 185, 235))
    p.drawText(QPointF(rx, y0 + 42), step_txt)

    f_h = QFont("Segoe UI", 9)                           # last few actions, fading with age
    fm_h = QFontMetrics(f_h)
    p.setFont(f_h)
    shown = 0
    for label, stamp in list(hud.get("recent") or [])[:3]:
        fade = 1.0 - (now - stamp) / 8.0
        if fade <= 0:
            continue
        a = int(170 * fade * (1 - 0.18 * shown))
        txt = fm_h.elidedText(str(label), Qt.ElideRight, 320)
        tw = fm_h.horizontalAdvance(txt) + 28
        yy = (y0 + ph + 10 + shown * 22) if pos == "top" else (y0 - 29 - shown * 22)
        chip = QRectF((w - tw) / 2.0, yy, tw, 19)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(18, 20, 30, int(a * 0.8)))
        p.drawRoundedRect(chip, 9.5, 9.5)
        p.setPen(QColor(210, 216, 232, a))
        p.drawText(chip, Qt.AlignCenter, txt)
        shown += 1
    p.restore()
    return rect, shown * 22.0


# ---- the agent's own cursor: glides to each target (the real pointer teleports) ---------------------
def cursor_path() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(0, 0)
    for x, y in ((0, 19), (4.6, 14.8), (8.2, 22.5), (11.2, 21.2), (7.7, 13.6), (13.5, 13.4)):
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def paint_cursor(p, x, y, now, col, name, press=0.0, level=1.0):
    """Figma-style named pointer. press 1..0 = click squash + ripple; level = overall fade."""
    if level <= 0.01:
        return
    col = QColor(col)
    p.save()
    p.setOpacity(max(0.0, min(1.0, level)))
    p.setBrush(Qt.NoBrush)
    if press > 0:
        p.setPen(QPen(rgba(col, 190 * press), 2.0))
        r = 5 + 20 * (1 - press)
        p.drawEllipse(QPointF(x, y), r, r)
    p.translate(x, y)
    s = 1.0 - 0.14 * press
    p.scale(s, s)
    path = cursor_path()
    for width, a in ((10, 28), (6.5, 50), (3.5, 80)):    # soft glow behind the arrow
        p.setPen(QPen(rgba(col, a), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    p.setPen(QPen(QColor(10, 12, 20, 150), 3.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path.translated(0.8, 1.4))                # drop shadow
    p.setPen(QPen(QColor(255, 255, 255, 245), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(QBrush(col))
    p.drawPath(path)
    p.restore()

    p.save()
    p.setOpacity(max(0.0, min(1.0, level)))
    f = QFont("Segoe UI", 8, QFont.DemiBold)
    fm = QFontMetrics(f)
    label = str(name or "Claude")
    tw = fm.horizontalAdvance(label) + 18
    tag = QRectF(x + 15, y + 21, tw, 19)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(0, 0, 0, 55))
    p.drawRoundedRect(tag.translated(0, 1.5), 9.5, 9.5)
    p.setBrush(rgba(col, 240))
    p.drawRoundedRect(tag, 9.5, 9.5)
    p.setFont(f)
    p.setPen(QColor(14, 16, 24) if luminance(col) > 150 else QColor(255, 255, 255))
    p.drawText(tag, Qt.AlignCenter, label)
    p.restore()
