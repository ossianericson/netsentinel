"""Command palette — Ctrl+K fuzzy launcher for pages and actions."""

from PyQt6.QtCore import Qt, QEvent, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QApplication, QDialog, QLineEdit, QListWidget, QListWidgetItem, QStyle,
    QStyledItemDelegate, QVBoxLayout, QWidget,
)

from modules.device_naming import brand_name
from ui import styles as _s

# Filler words people type in a question; they carry no meaning for the search.
_STOP_WORDS = frozenset({
    "a", "an", "the", "is", "are", "my", "me", "i", "to", "on", "in", "of", "for",
    "by", "it", "this", "that", "any", "anything", "how", "do", "does", "can",
    "why", "with",
})


def _stem(word: str) -> str:
    """Crude English stem so "dropping" finds "drop" and "devices" finds "device"."""
    for suffix in ("ping", "ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _one_spelling(text: str) -> str:
    return text.lower().replace("wi-fi", "wifi").replace("\u2019", "'")


def rank_matches(query: str, items: list) -> list:
    """Items matching *query*, best first (trust week, session 6).

    v2.8.0 matched only when the whole query was one substring, so a question
    such as "who is on my wifi" found nothing. Now every meaningful word must
    appear (stemmed), the old whole-phrase match still always matches and ranks
    first, and a word in the label ranks above a word only in the description.
    Ties keep the original order (pages, then features, then actions).
    """
    asked = _one_spelling(query).split()
    typed = [w for w in (t.strip("?!.,;:\"") for t in asked) if w]
    if not typed:
        return [it for it in items if it.get("kind") != "separator"]
    q = " ".join(typed)
    stems = [_stem(w.removesuffix("'s")) for w in ([t for t in typed if t not in _STOP_WORDS] or typed)]
    scored = []
    for pos, it in enumerate(items):
        if it.get("kind") == "separator":
            continue
        label = it.get("label", "").lower()
        text = _one_spelling(f"{it.get('search') or ''} {label}")
        phrase = q in text
        if not phrase and not all(s in text for s in stems):
            continue
        score = (100 if phrase else 0) + 10 * sum(s in label for s in stems)
        scored.append((-score, pos, it))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [it for _, _, it in scored]


class _ShortcutDelegate(QStyledItemDelegate):
    """Draws keyboard shortcut text right-aligned on palette items that have one."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        shortcut = index.data(Qt.ItemDataRole.UserRole + 1)
        if shortcut:
            painter.save()
            is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
            painter.setPen(QColor(_s.WHITE if is_selected else _s.TEXT_SECONDARY))
            f = QFont()
            f.setPointSize(9)
            painter.setFont(f)
            painter.drawText(
                option.rect.adjusted(0, 0, -14, 0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                shortcut,
            )
            painter.restore()


class CommandPalette(QDialog):
    page_requested   = pyqtSignal(str)   # emits page label
    action_requested = pyqtSignal(str)   # emits action key or "__device__IP" or "__alert__ID"

    def __init__(self, items: list, parent=None):
        """items: list of {'icon': str, 'label': str, 'kind': 'page'|'action'}"""
        super().__init__(parent, Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self._all_items = items
        self._data_items: list[dict] = []  # pre-loaded device + alert items
        self._build()

    def _build(self):
        self.setMinimumWidth(500)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        wrap = QWidget()
        wrap.setObjectName("paletteWrap")
        wrap.setStyleSheet(
            f"QWidget#paletteWrap {{"
            f"  background:{_s.BG_CARD};"
            f"  border:1px solid {_s.ACCENT};"
            f"  border-radius:8px;"
            f"}}"
        )
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)

        self._search = QLineEdit()
        self._search.setPlaceholderText("  Search pages, devices, actions… (Ctrl+K)")
        self._search.setFixedHeight(42)
        self._search.setStyleSheet(
            f"QLineEdit {{"
            f"  background:{_s.BG_CARD}; color:{_s.TEXT_PRIMARY};"
            f"  border:none; border-bottom:1px solid {_s.BORDER};"
            f"  padding:0 14px; font-size:14px;"
            f"  border-top-left-radius:8px; border-top-right-radius:8px;"
            f"}}"
        )
        self._search.textChanged.connect(self._filter)
        self._search.installEventFilter(self)
        wl.addWidget(self._search)

        self._list = QListWidget()
        self._list.setFixedHeight(320)
        self._list.setStyleSheet(
            f"QListWidget {{"
            f"  background:{_s.BG_CARD}; border:none; outline:none;"
            f"  border-bottom-left-radius:8px; border-bottom-right-radius:8px;"
            f"}}"
            f"QListWidget::item {{"
            f"  padding:9px 14px; color:{_s.TEXT_PRIMARY}; background:{_s.BG_CARD}; font-size:12px; border:none;"
            f"}}"
            f"QListWidget::item:selected {{"
            f"  background:{_s.ACCENT}; color:{_s.WHITE}; border-radius:0;"
            f"}}"
            f"QListWidget::item:hover:!selected {{ background:{_s.BG_HOVER}; color:{_s.TEXT_PRIMARY}; }}"
        )
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.setItemDelegate(_ShortcutDelegate(self._list))
        self._list.itemClicked.connect(self._activate)
        wl.addWidget(self._list)

        outer.addWidget(wrap)
        self._populate(self._all_items)

    def _populate(self, items: list, show_tip: bool = False):
        self._list.clear()
        first_selectable = None
        for it in items:
            icon  = it.get("icon", "")
            label = it.get("label", "")
            kind  = it.get("kind", "page")
            if kind == "separator":
                row = QListWidgetItem(f"  {label.upper()}")
                row.setFlags(Qt.ItemFlag.NoItemFlags)
                row.setForeground(QColor(_s.TEXT_SECONDARY))
                f = QFont()
                f.setPointSize(8)
                f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
                row.setFont(f)
            else:
                row = QListWidgetItem(f"  {icon}  {label}")
                row.setData(Qt.ItemDataRole.UserRole, it)
                shortcut = it.get("shortcut", "")
                if shortcut:
                    row.setData(Qt.ItemDataRole.UserRole + 1, shortcut)
                if kind in ("action", "recent"):
                    row.setForeground(QColor(_s.TEXT_SECONDARY))
                if first_selectable is None:
                    first_selectable = self._list.count()
            self._list.addItem(row)
        if show_tip:
            _tip = QListWidgetItem("  💡  Tip: type an IP address to find a device")
            _tip.setFlags(Qt.ItemFlag.NoItemFlags)
            _f = QFont()
            _f.setPointSize(9)
            _f.setItalic(True)
            _tip.setFont(_f)
            _tip.setForeground(QColor(_s.TEXT_SECONDARY))
            self._list.addItem(_tip)
        if first_selectable is not None:
            self._list.setCurrentRow(first_selectable)

    def load_recent_data(self, store) -> None:
        """Pre-load known devices, recent alerts, and active CVEs from MetricStore."""
        self._data_items = []
        if store is None:
            return
        try:
            import time as _t
            devices = list(store.get_known_devices().values())
            for d in devices:
                ip = d.ip or ""
                mac = d.mac or ""
                vendor = d.vendor or ""
                name = d.custom_name or d.hostname or ""
                label = " · ".join(t for t in (f"Device — {ip}", name, brand_name(vendor)) if t)
                self._data_items.append({
                    "icon": "◆", "label": label, "kind": "device",
                    "ip": ip, "mac": mac, "search": f"{ip} {mac} {vendor} {name}".lower(),
                })
            alerts = store.get_recent_alerts(hours=168, limit=20)
            for a in alerts:
                ts = a.get("ts", 0)
                ago_s = _t.time() - ts
                if ago_s < 3600:
                    ago = f"{int(ago_s // 60)}m ago"
                elif ago_s < 86400:
                    ago = f"{int(ago_s // 3600)}h ago"
                else:
                    ago = f"{int(ago_s // 86400)}d ago"
                rule = a.get("rule_name", a.get("rule", "Alert"))
                host = a.get("host", "")
                label = f"Alert — {rule}" + (f" · {host}" if host else "") + f" · {ago}"
                self._data_items.append({
                    "icon": "▲", "label": label, "kind": "alert",
                    "alert": a, "search": f"{rule} {host}".lower(),
                })
            # CVEs — searchable by CVE ID, service, or host
            try:
                cves = store.list_cve_lifecycles() or []
                for c in cves[:50]:
                    cve_id = c.get("cve_id", "")
                    svc    = c.get("service", "")
                    host   = c.get("host", "")
                    sev    = c.get("severity", "")
                    label  = f"CVE — {cve_id}" + (f" · {svc}" if svc else "") + (f" · {host}" if host else "")
                    self._data_items.append({
                        "icon": "■", "label": label, "kind": "page",
                        "real_label": "CVE Tracker",
                        "search": f"{cve_id} {svc} {host} {sev}".lower(),
                    })
            except Exception:
                pass  # non-fatal — CVE table may not exist on older DB schemas
        except Exception:
            pass  # non-fatal

        if self._data_items:
            all_with_data = list(self._all_items) + [
                {"kind": "separator", "label": "Recent data"},
            ] + self._data_items
        else:
            all_with_data = self._all_items
        self._combined_items = all_with_data

    def _filter(self, text: str):
        text = text.strip()
        source = getattr(self, "_combined_items", self._all_items)
        if not text:
            self._populate(source, show_tip=True)
            return
        self._populate(rank_matches(text, source))

    def _activate(self, item: QListWidgetItem):
        data = item.data(Qt.ItemDataRole.UserRole)
        if data is None:
            return
        kind = data.get("kind", "page")
        if kind == "page":
            self.page_requested.emit(data.get("real_label") or data["label"])
        elif kind == "device":
            self.action_requested.emit(f"__device__{data.get('ip') or data.get('mac', '')}")
        elif kind == "alert":
            import json as _json
            self.action_requested.emit(f"__alert__{_json.dumps(data.get('alert', {}))}")
        elif kind == "recent":
            self.action_requested.emit(f"__recent__{data.get('id', data['label'])}")
        else:
            self.action_requested.emit(data["label"])
        self.accept()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress:
            # Close if the click landed outside our own geometry.
            # This handles both the app-level filter (installed in showEvent for
            # non-modal show()) and the search-box filter (legacy).
            if not self.geometry().contains(event.globalPosition().toPoint()):
                self.reject()
                return False
        if obj is self._search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                cur = self._list.currentItem()
                if cur:
                    self._activate(cur)
                return True
            if key == Qt.Key.Key_Down:
                self._list.setCurrentRow(min(self._list.currentRow() + 1, self._list.count() - 1))
                return True
            if key == Qt.Key.Key_Up:
                self._list.setCurrentRow(max(self._list.currentRow() - 1, 0))
                return True
        return False

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.reject()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cur = self._list.currentItem()
            if cur:
                self._activate(cur)
        elif key == Qt.Key.Key_Down:
            self._list.setCurrentRow(min(self._list.currentRow() + 1, self._list.count() - 1))
        elif key == Qt.Key.Key_Up:
            self._list.setCurrentRow(max(self._list.currentRow() - 1, 0))
        else:
            super().keyPressEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._search.clear()
        self._populate(getattr(self, "_combined_items", self._all_items), show_tip=True)
        if self.parent():
            pw  = self.parent()
            geo = pw.frameGeometry()
            x   = geo.x() + (geo.width() - self.width()) // 2
            y   = geo.y() + geo.height() // 5
            self.move(x, y)
        self.activateWindow()
        self._search.setFocus()
        QApplication.instance().installEventFilter(self)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)
        # Return focus to the main window so it doesn't fall through to the Desktop.
        if self.parent():
            self.parent().activateWindow()
