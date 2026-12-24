"""Child process for test_network_map_page.py's RULE-WIN30 test — native-window cascade.

Not a test module (no ``test_`` prefix). It needs the REAL platform plugin: under
``-platform offscreen`` Qt never makes a native child's ancestors native, so the parent's
offscreen QApplication cannot see the cascade at all. Nothing is shown on screen
(``WA_DontShowOnScreen``).

Builds the Dashboard's shape — one QStackedWidget holding the real NetworkMapPage beside a
plain QTabWidget page (the Network Logger's container) — runs the real
``_try_init_webengine()`` with a stand-in WebEngine module, and prints one ``RESULT:`` line
holding a JSON object of ``{name: has_native_window}``. argv[1] is ``classic`` or
``interactive``: the view tab that is current when the web view is built.
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests._hermetic_qsettings import install as _install_hermetic_qsettings  # noqa: E402

_install_hermetic_qsettings()   # never write the developer's real registry (RULE-T8)

from tests._hermetic_keyring import install as _install_hermetic_keyring  # noqa: E402

_install_hermetic_keyring()     # never touch the developer's real keyring (RULE-T8)

from tests._hermetic_network import install as _install_hermetic_network  # noqa: E402

_install_hermetic_network()     # no live speed-test server fetch (trust week S9)

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

_APP = QApplication([sys.argv[0]])  # module global: a discarded app is GC'd mid-run


class _StandInView(QWidget):
    """A plain widget where QWebEngineView goes; only the calls _try_init_webengine() makes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._page = MagicMock()

    def setPage(self, page):  # noqa: N802
        pass

    def page(self):
        return self._page

    def setHtml(self, html):  # noqa: N802
        pass


class _StandInPage:
    def __init__(self, *args, **kwargs):
        pass


def _install_stand_in_webengine() -> None:
    widgets = types.ModuleType("PyQt6.QtWebEngineWidgets")
    widgets.QWebEngineView = _StandInView
    core = types.ModuleType("PyQt6.QtWebEngineCore")
    core.QWebEnginePage = _StandInPage
    core.QWebEngineScript = MagicMock()
    channel = types.ModuleType("PyQt6.QtWebChannel")
    channel.QWebChannel = MagicMock()
    sys.modules["PyQt6.QtWebEngineWidgets"] = widgets
    sys.modules["PyQt6.QtWebEngineCore"] = core
    sys.modules["PyQt6.QtWebChannel"] = channel


def main() -> None:
    _install_stand_in_webengine()
    from ui.pages.network_map_page import NetworkMapPage

    top = QWidget()
    top.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    stack = QStackedWidget()
    QVBoxLayout(top).addWidget(stack)
    page = NetworkMapPage()
    page._webengine_init_attempted = True    # init is driven below, not by showEvent
    page._traffic_overlay_defaulted = True   # no Scapy sniffer from showEvent
    page._traffic_overlay = False
    # The map content, as after any scan or the startup cached-scan restore. In the empty state
    # the container is not created yet when WA_NativeWindow is set, and nothing climbs.
    page._outer_stack.setCurrentIndex(1)
    # argv[1]: which view tab is current. "classic" is what the page starts on (WebEngine is
    # not loaded at construction); "interactive" is the user's choice once it is.
    if sys.argv[1:] == ["interactive"]:
        page._inner_tab.setCurrentIndex(0)
    sibling = QTabWidget()
    sibling_content = QWidget()
    sibling.addTab(sibling_content, "Activity Log")
    stack.addWidget(page)
    stack.addWidget(sibling)

    top.resize(1000, 700)
    top.show()
    _APP.processEvents()
    page._try_init_webengine()
    _APP.processEvents()

    wrapper = getattr(page, "_interactive_tab", None)   # absent before the RULE-WIN30 fix
    result = {
        "web_available": bool(page._web_available),
        "web container": page._interactive_container.windowHandle() is not None,
        "Interactive tab wrapper": wrapper is not None and wrapper.windowHandle() is not None,
        "Classic view": page._classic_widget.windowHandle() is not None,
        "inner tab widget": page._inner_tab.windowHandle() is not None,
        "Network Map page": page.windowHandle() is not None,
        "page stack": stack.windowHandle() is not None,
        "sibling QTabWidget page": sibling.windowHandle() is not None,
        "sibling page content": sibling_content.windowHandle() is not None,
    }
    print("RESULT:" + json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
