"""Controller-friendly system menu; presentation and navigation only.

Usage::

    menu = SystemMenu()
    menu.set_items('audio', [{'id': 'volume', 'label': '扬声器音量',
                            'value': '60%', 'kind': 'choice',
                            'description': '按左右调整音量。'}])
    menu.open('audio')
    event = menu.handle('a')  # Move from categories into the current item list.
    event = menu.handle('right')  # {'type': 'adjust', ..., 'delta': 1}
    menu.draw(canvas)

The caller handles events and refreshes displayed values with set_items(). This
module never changes a setting, writes a file, or owns SDL input. Descriptions
wrap in a dedicated help panel; up to four lines at 23 px fit at native size.
Public state: active, category, focus ('categories'/'items'), busy, message.
Each category retains its item position and scroll when refreshed or revisited.
Calling open() focuses the category list; close() preserves navigation state.
"""
from __future__ import annotations


# Keep this module independent of SDL so navigation can be checked headlessly.
BG = (18, 21, 25)
PANEL = (27, 31, 35)
TEXT = (232, 232, 226)
MUTED = (178, 181, 179)
GOLD = (190, 169, 135)
LINE = (58, 61, 64)
DIM = (124, 130, 131)

CATEGORIES = (
    ('lights', '机器灯光'),
    ('games', '游戏设置'),
    ('interface', '界面设置'),
    ('controls', '按键设置'),
    ('audio', '功能设置'),
    ('network', '网络设置'),
    ('collections', '游戏专辑'),
    ('system', '系统设置'),
    ('power', '退出与电源'),
)


class SystemMenu:
    """Nine categories with seven visible rows and remembered per-list focus."""

    categories = CATEGORIES
    visible_rows = 8

    def __init__(self):
        self.active = False
        self.category = 'interface'
        self.focus = 'categories'
        self.busy = False
        self.message = ''
        self._items = {key: [] for key, _ in CATEGORIES}
        self._indices = {key: 0 for key, _ in CATEGORIES}
        self._scrolls = {key: 0 for key, _ in CATEGORIES}

    def open(self, category='interface'):
        if category not in self._items:
            raise ValueError('Unknown system menu category: ' + str(category))
        self.category = category
        self.active = True
        self.focus = 'categories'
        self._clamp()

    def close(self):
        self.active = False

    @property
    def index(self):
        """Current right-side selection, or zero when the list is empty."""
        return self._indices[self.category]

    @property
    def selected_item(self):
        items = self._items[self.category]
        return items[self.index] if items else None

    def set_items(self, category, items):
        """Replace a display snapshot, preserving the selected item by its id.

        Required keys are id and label. Optional keys: value, description,
        kind ('toggle', 'choice', 'action', 'info'), enabled (default True).
        The caller's list and dictionaries are copied, never mutated.
        """
        if category not in self._items:
            raise ValueError('Unknown system menu category: ' + str(category))
        before = self._items[category]
        old_index = self._indices[category]
        selected_id = before[old_index]['id'] if before else None
        snapshot = []
        seen = set()
        for source in items:
            item = dict(source)
            if 'id' not in item or 'label' not in item:
                raise ValueError('System menu items require id and label')
            if item['id'] in seen:
                raise ValueError('Duplicate system menu item id: ' + str(item['id']))
            seen.add(item['id'])
            item.setdefault('kind', 'action')
            if item['kind'] not in ('toggle', 'choice', 'action', 'info'):
                raise ValueError('Unknown system menu item kind: ' + str(item['kind']))
            item.setdefault('enabled', True)
            snapshot.append(item)
        self._items[category] = snapshot
        for index, item in enumerate(snapshot):
            if item['id'] == selected_id:
                self._indices[category] = index
                break
        self._clamp(category)

    def _clamp(self, category=None):
        category = category or self.category
        count = len(self._items[category])
        index = max(0, min(self._indices[category], count - 1))
        scroll = max(0, min(self._scrolls[category], max(0, count - self.visible_rows)))
        if index < scroll:
            scroll = index
        elif index >= scroll + self.visible_rows:
            scroll = index - self.visible_rows + 1
        self._indices[category] = index
        self._scrolls[category] = scroll

    def handle(self, action):
        """Accept the app's lower-case actions and return an event or None.

        A/right enters a category. B returns to categories, then closes.
        Up/down stops at list ends. Left/right adjusts choices/toggles;
        A activates any enabled non-info row. All changes are caller-owned.
        While busy, navigation and B still work, but setting events are blocked.
        """
        if not self.active:
            return None
        if action == 'b':
            if self.focus == 'items':
                self.focus = 'categories'
                return None
            self.close()
            return {'type': 'close'}
        if self.focus == 'categories':
            if action in ('up', 'down'):
                keys = [key for key, _ in CATEGORIES]
                index = keys.index(self.category)
                next_index = max(0, min(index + (-1 if action == 'up' else 1), len(keys) - 1))
                if next_index != index:
                    self.category = keys[next_index]
                    self._clamp()
                    return {'type': 'category', 'category': self.category}
            elif action in ('a', 'right') and self._items[self.category]:
                self.focus = 'items'
            return None
        if action in ('up', 'down'):
            self._indices[self.category] += -1 if action == 'up' else 1
            self._clamp()
            return None
        item = self.selected_item
        if not item or not item.get('enabled', True) or self.busy or item['kind'] == 'info':
            return None
        if action == 'a':
            return {'type': 'activate', 'category': self.category, 'item': item['id']}
        if action in ('left', 'right') and item['kind'] in ('toggle', 'choice'):
            return {'type': 'adjust', 'category': self.category, 'item': item['id'],
                    'delta': -1 if action == 'left' else 1}
        return None

    @staticmethod
    def _value(item):
        value = item.get('value', '')
        if isinstance(value, bool):
            return '开启' if value else '关闭'
        return '' if value is None else str(value)

    def draw(self, canvas):
        """Paint only y=98..704. The caller draws the shared header/footer."""
        if not self.active:
            return
        c = canvas
        c.rect(0, 98, 1024, 606, BG)
        c.text('主菜单', 40, 117, 31, TEXT, bold=True)
        category_label = dict(CATEGORIES)[self.category]
        c.text(category_label, 326, 119, 30, GOLD, bold=True)
        c.round_rect(38, 177, 242, 507, 11, PANEL)
        c.round_rect(302, 177, 684, 507, 11, PANEL)
        c.line(302, 164, 986, 164, LINE, 100)

        left_focus = self.focus == 'categories'
        for index, (key, label) in enumerate(CATEGORIES):
            y = 187 + index * 53
            selected = key == self.category
            if selected:
                c.round_rect(47, y, 224, 48, 7, (67, 60, 48) if left_focus else (44, 43, 38))
                c.round_rect(47, y+11, 3, 26, 1, GOLD, 255 if left_focus else 145)
            c.text(label, 67, y+6, 25, GOLD if selected else MUTED,
                   width=169, bold=selected)
            if selected:
                c.text('›', 253, y+5, 25, GOLD, align='center')

        items = self._items[self.category]
        if items:
            c.text(f'{self.index + 1} / {len(items)}', 982, 128, 21, MUTED, align='right')
        else:
            c.text('暂无可用选项', 644, 305, 26, MUTED, align='center')

        start = self._scrolls[self.category]
        for offset, item in enumerate(items[start:start+self.visible_rows]):
            index = start + offset
            y = 189 + offset * 44
            selected = index == self.index
            focused = selected and not left_focus
            enabled = item.get('enabled', True)
            if selected:
                c.round_rect(315, y, 655, 40, 7, (76, 67, 52) if focused else (38, 42, 44))
                if focused:
                    c.round_rect(315, y+9, 3, 22, 1, GOLD)
            color = TEXT if enabled else DIM
            value_color = GOLD if enabled and item['kind'] != 'info' else MUTED if enabled else DIM
            c.text(item['label'], 336, y+4, 25, color, width=328, bold=focused)
            value = self._value(item)
            # Information rows carry no misleading action arrow.
            if item['kind'] == 'action':
                c.text(value, 930, y+5, 23, value_color, width=248, align='right')
                if enabled:
                    c.text('›', 951, y+4, 25, GOLD, align='center')
            else:
                c.text(value, 949, y+5, 24, value_color, width=270, align='right')

        if len(items) > self.visible_rows:
            track_y, track_h = 196, self.visible_rows * 44 - 16
            thumb_h = max(28, track_h * self.visible_rows / len(items))
            thumb_y = track_y + (track_h-thumb_h) * start / (len(items)-self.visible_rows)
            c.round_rect(978, track_y, 3, track_h, 1, LINE)
            c.round_rect(978, thumb_y, 3, thumb_h, 1, GOLD)

        c.line(326, 542, 962, 542, LINE, 155)
        item = self.selected_item
        if self.message:
            help_text = str(self.message)
        elif self.busy:
            help_text = '正在处理，请稍候。'
        elif item:
            help_text = str(item.get('description') or '')
            if not help_text and not item.get('enabled', True):
                help_text = '当前不可用。'
        else:
            help_text = '上下选择左侧分类。'
        if help_text:
            c.paragraph(help_text, 328, 554, 626, 23, GOLD if self.message else MUTED,
                        lines=4, gap=6)
