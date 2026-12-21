"""
The report table as a PNG (Pillow). Font: CALL_REPORT_FONT_PATH, else DejaVu Sans (Ubuntu fonts-dejavu-core),
else Arial (Windows, for local runs), else Pillow's built-in scalable font, so it always renders.
"""
import io
import os

from PIL import Image, ImageDraw, ImageFont

from .daily_calls import format_talk

WIDTH = 1200
MARGIN = 40
ROW_H = 54
HEADER_H = 62

INK = (31, 41, 55)
MUTED = (100, 116, 139)
HEAD_BG = (30, 58, 95)
HEAD_INK = (255, 255, 255)
ZEBRA = (243, 246, 250)
TOTAL_BG = (226, 232, 240)
RULE = (203, 213, 225)
WARN_BG = (255, 247, 230)
WARN_INK = (146, 64, 14)

COLUMNS = (  # (title, key, width)
    ('Name', 'name', 285),
    ('Outgoing', 'outgoing', 125),
    ('Incoming', 'incoming', 125),
    ('Connected', 'connected', 150),
    ('Not picked up', 'not_picked_up', 190),
    ('Missed', 'missed', 105),
    ('Talk time', 'talk_seconds', 140),
)  # widths add up to WIDTH - 2 * MARGIN

REGULAR_CANDIDATES = ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 'C:/Windows/Fonts/arial.ttf')
BOLD_CANDIDATES = ('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 'C:/Windows/Fonts/arialbd.ttf')


class _Fonts:
    def __init__(self, font_path=''):
        self.font_path = font_path
        self.regular_path = self._first([font_path] if font_path else [], REGULAR_CANDIDATES)
        self.bold_path = self._first([], BOLD_CANDIDATES) if not font_path else font_path
        # No separate bold file (custom font or built-in): bold is drawn with a thin stroke
        self.fake_bold = not self.bold_path or self.bold_path == self.regular_path

    @staticmethod
    def _first(preferred, candidates):
        for path in (*preferred, *candidates):
            if path and os.path.exists(path):
                return path
        return None

    def get(self, size, bold=False):
        path = self.bold_path if bold and not self.fake_bold else self.regular_path
        if path:
            return ImageFont.truetype(path, size)
        return ImageFont.load_default(size=size)


def _fit(draw, text, font, width):
    """Text shortened with an ellipsis to fit width pixels."""
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + '...', font=font) > width:
        text = text[:-1]
    return text.rstrip() + '...'  # ASCII: every fallback font has it


def footer_lines(report):
    """Lines under the table (also used by tests, since the PNG itself cannot be read back as text)."""
    lines = []
    if report.get('admin_calls'):
        n = report['admin_calls']
        lines.append(('note', f"+{n} admin call{'s' if n != 1 else ''} (not included above)"))
    if any(not r.get('agent_enabled', True) for r in report['rows']):
        lines.append(('note', '* Smartflo number switched off; calls made before that are shown'))
    y = report.get('yesterday_final')
    if y:
        lines.append(('warn', f"Yesterday final: Total {y['total']}, Connected {y['connected']}, "
                              f"Not picked up {y['not_picked_up']}, Missed {y['missed']}"))
    return lines


def _cell(row, key):
    if key == 'talk_seconds':
        return format_talk(row['talk_seconds'])
    if key == 'name':
        return row['name'] + ('' if row.get('agent_enabled', True) else ' *')
    return str(row[key])


def render_png(report, font_path=''):
    """PNG bytes of the report table."""
    fonts = _Fonts(font_path)
    f_title, f_sub = fonts.get(34, bold=True), fonts.get(22)
    f_head, f_body, f_bold = fonts.get(21, bold=True), fonts.get(22), fonts.get(22, bold=True)
    f_note = fonts.get(20)
    bold_stroke = 1 if fonts.fake_bold else 0

    rows = report['rows']
    footers = footer_lines(report)
    table_top = MARGIN + 100
    table_h = HEADER_H + ROW_H * (len(rows) or 1) + ROW_H
    height = table_top + table_h + 24 + 40 * len(footers) + 36 + MARGIN
    img = Image.new('RGB', (WIDTH, height), 'white')
    d = ImageDraw.Draw(img)

    d.text((MARGIN, MARGIN), f"Sales calls · {report['date_label']}", font=f_title, fill=INK,
           stroke_width=bold_stroke, stroke_fill=INK)
    d.text((MARGIN, MARGIN + 50), f"Smartflo calls started 12:00 AM to {report['up_to_label']} IST",
           font=f_sub, fill=MUTED)

    x_edges = [MARGIN]
    for _, _, w in COLUMNS:
        x_edges.append(x_edges[-1] + w)
    right = x_edges[-1]

    def draw_row(y, h, values, base_font, fill_bg=None, ink=INK, stroke=0, shrink=False):
        if fill_bg:
            d.rectangle([MARGIN, y, right, y + h], fill=fill_bg)
        for i, (text, (_, key, w)) in enumerate(zip(values, COLUMNS)):
            pad = 14
            font = base_font
            if shrink:  # column titles get smaller rather than cut (DejaVu is wider than Arial)
                size = getattr(font, 'size', 0)
                while size > 14 and d.textlength(text, font=font) > w - 2 * pad:
                    size -= 1
                    font = fonts.get(size, bold=True)
            text = _fit(d, text, font, w - 2 * pad)
            ty = y + (h - getattr(font, 'size', 20)) / 2 - 2
            if key == 'name':
                d.text((x_edges[i] + pad, ty), text, font=font, fill=ink, stroke_width=stroke, stroke_fill=ink)
            else:
                tw = d.textlength(text, font=font)
                d.text((x_edges[i + 1] - pad - tw, ty), text, font=font, fill=ink, stroke_width=stroke, stroke_fill=ink)

    y = table_top
    draw_row(y, HEADER_H, [c[0] for c in COLUMNS], f_head, HEAD_BG, HEAD_INK, bold_stroke, shrink=True)
    y += HEADER_H
    if not rows:
        d.text((MARGIN + 14, y + 14), 'No sales agents with Smartflo calls', font=f_body, fill=MUTED)
        y += ROW_H
    for i, row in enumerate(rows):
        draw_row(y, ROW_H, [_cell(row, key) for _, key, _ in COLUMNS], f_body, ZEBRA if i % 2 else None)
        y += ROW_H
    d.line([MARGIN, y, right, y], fill=RULE, width=2)
    totals = {**report['totals'], 'name': 'TOTAL', 'agent_enabled': True}
    draw_row(y, ROW_H, [_cell(totals, key) for _, key, _ in COLUMNS], f_bold, TOTAL_BG, INK, bold_stroke)
    y += ROW_H + 24

    for kind, text in footers:
        if kind == 'warn':
            d.rectangle([MARGIN, y - 4, right, y + 32], fill=WARN_BG)
            d.text((MARGIN + 14, y), text, font=f_note, fill=WARN_INK, stroke_width=bold_stroke, stroke_fill=WARN_INK)
        else:
            d.text((MARGIN, y), text, font=f_note, fill=MUTED)
        y += 40
    d.text((MARGIN, y + 4), 'Talk time = connected talk time. Not picked up = outgoing not answered. '
                            'Missed = incoming not answered.', font=fonts.get(17), fill=MUTED)

    out = io.BytesIO()
    img.save(out, format='PNG', optimize=True)
    return out.getvalue()
