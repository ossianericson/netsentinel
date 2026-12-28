"""Adding a router integration as its owner does it: the real page and dialog, the real library, and a
simulated router (tests/_simulated_routers.py).

The libraries were only half of it. "Suggested for your network" asked for no password, and added
nothing when another integration was there already. The four routers with user names only ever got
"admin" or "root". After a changed password the card read "Plugin error — AUTH: …" and had no button for
the new one. Ten failed checks, which is a router that is off for half an hour, ended the checking until
the next start of the app.
"""
from __future__ import annotations

import json
import shutil
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import keyring
import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QFormLayout, QLabel, QPushButton

from modules.hw_detect import load_catalogue
from modules.utils import get_app_data_dir
from tests import _simulated_routers as sim
from tests.test_home_ack_button_glyph import _ink_pixels
from tests.test_router_integrations_golden import _other_port
from ui.widgets import credential_dialog, hub_helpers
from ui.widgets.hub_card import HubCard

ROOT = Path(__file__).resolve().parents[1]
WRONG = "Mypass-4711"


def _until(done, seconds: float = 20.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        if done():
            return True
        time.sleep(0.01)
    return False


def _forget_everything() -> None:
    settings = QSettings("NetSentinel", "NetSentinel")
    settings.remove("hardware")
    settings.sync()
    shutil.rmtree(get_app_data_dir() / "plugins", ignore_errors=True)
    shutil.rmtree(Path.home() / ".netsentinel", ignore_errors=True)


@pytest.fixture
def page(monkeypatch):
    from ui.pages.hardware_integration_page import HardwareIntegrationPage
    _forget_everything()
    monkeypatch.setattr("ui.pages.hardware_integration_page.QFileSystemWatcher", lambda *_a, **_k: MagicMock())
    made = HardwareIntegrationPage()
    yield made
    made.closedown()
    made._tick_timer.stop()
    made.deleteLater()
    for _ in range(3):
        QApplication.processEvents()
    _forget_everything()


@pytest.fixture
def router(monkeypatch):
    """An ASUS router whose owner chose the name "anna"."""
    monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
    made = sim.AsusWrt()
    made.user = "anna"
    made.address = _other_port(monkeypatch, made)
    yield made
    made.close()


def _fields(dlg) -> dict:
    form = dlg.findChild(QFormLayout)
    return {form.itemAt(row, QFormLayout.ItemRole.LabelRole).widget().text():
            form.itemAt(row, QFormLayout.ItemRole.FieldRole).widget() for row in range(form.rowCount())}


def _the_owner_types(monkeypatch, **answers) -> list:
    """The next dialogs are filled in with ``answers`` and tested. Returns the fields each one had."""
    asked = []

    def drive(dlg):
        fields = _fields(dlg)
        asked.append({label: field.text() for label, field in fields.items()})
        for label, text in answers.items():
            fields[label.replace("_", " ")].setText(text)
        next(b for b in dlg.findChildren(QPushButton) if b.text() == "Test && Add").click()
        _until(dlg.result)
        answer = dlg.result()
        dlg.deleteLater()
        return answer
    monkeypatch.setattr(credential_dialog, "run_dialog", drive)
    return asked


def _suggested(name: str) -> dict:
    plugin = next(p for p in load_catalogue()["plugins"] if p.get("file") == f"plugins/{name}")
    return {"plugin": plugin, "confidence": 0.8, "signals": ["gateway"]}


def _card(page, name: str) -> HubCard:
    return next(c for c in page._cards.values() if Path(c._path).name == name)


def _words(card: HubCard) -> str:
    return card._metrics_lbl.text()


def test_a_suggested_router_is_added_with_the_name_and_password_of_its_owner(page, router, monkeypatch):
    hub_helpers._save_instances([{"id": "mine", "path": "/gone/deco_plugin.py", "ip": "192.168.68.1", "name": "Deco"}])
    asked = _the_owner_types(monkeypatch, IP_Address=router.address, User_name="anna", Password=sim.PASSWORD)

    shown = []
    page.plugin_result.connect(shown.append)
    page.on_hardware_detected([_suggested("asus_plugin.py")])
    install = next(b for b in page.findChildren(QPushButton) if "Install" in b.text() and b.toolTip())
    install.click()

    assert asked == [{"IP Address": "192.168.50.1", "User name": "admin", "Password": ""}]
    added = [i for i in hub_helpers._load_instances() if i["path"].endswith("asus_plugin.py")]
    assert len(added) == 1 and added[0]["ip"] == router.address
    assert Path(added[0]["path"]).parent == get_app_data_dir() / "plugins"
    # What the dialog's own test saw is on the page at once, with its time, before the first check.
    assert _until(lambda: shown and shown[0].get("_from_last_run") and time.time() - shown[0]["_ts"] < 60)
    assert _until(lambda: "3 clients" in _words(_card(page, "asus_plugin.py")))
    # Every check from now on signs in as anna, too.
    page._poll_workers[added[0]["id"]].trigger_now()
    assert _until(lambda: router.refused == 0 and "3 clients" in _words(_card(page, "asus_plugin.py")))


def test_what_is_already_added_is_not_suggested_again(page):
    hub_helpers._save_instances([{"id": "mine", "path": "/data/plugins/deco_plugin.py", "ip": "1.2.3.4", "name": "Deco"}])
    page.on_hardware_detected([_suggested("deco_plugin.py")])
    assert not page._tabs.isTabVisible(page._suggested_tab_idx)


def test_only_routers_with_user_names_are_asked_for_one(page, monkeypatch):
    seen = []
    monkeypatch.setattr(credential_dialog, "run_dialog", lambda dlg: seen.append(list(_fields(dlg))) or 0)
    for name in ("fritzbox_plugin.py", "netgear_plugin.py", "synology_plugin.py"):
        page._import_bundled(str(ROOT / "plugins" / name))
    assert seen == [["IP Address", "Password"], ["IP Address", "Password"], ["IP Address", "User name", "Password"]]


def test_a_changed_password_can_be_entered_on_the_card(page, router, monkeypatch):
    """The button was there, but no refused password ever showed it. The id of this integration is not
    the one that path and address make today: the plugin came from another folder once."""
    plugin = get_app_data_dir() / "plugins" / "asus_plugin.py"
    plugin.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "plugins" / "asus_plugin.py", plugin)
    hub_helpers._save_instances([{"id": "older-id", "path": str(plugin), "ip": router.address, "name": "Home router"}])
    hub_helpers._save_user("older-id", "anna")
    keyring.set_password("NetSentinel/plugin", "older-id", WRONG)
    page._rebuild_hub()
    page._start_poll_worker_inst("older-id")
    card = page._cards["older-id"]
    assert _until(lambda: not card._btn_update_cred.isHidden())
    assert _words(card).startswith("Authentication failed") and "AUTH" not in _words(card)

    _the_owner_types(monkeypatch, User_name="anna", Password=sim.PASSWORD)
    card._btn_update_cred.click()
    assert _until(lambda: "3 clients" in _words(page._cards["older-id"]))
    assert page._cards["older-id"]._btn_update_cred.isHidden()


def _an_added_router(page, router, password: str) -> HubCard:
    """The ASUS router, added by the dialog at another address than the plugin's own."""
    plugin = get_app_data_dir() / "plugins" / "asus_plugin.py"
    plugin.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "plugins" / "asus_plugin.py", plugin)
    ident = hub_helpers._instance_id(str(plugin), router.address)
    hub_helpers._save_instances([{"id": ident, "path": str(plugin), "ip": router.address, "name": "Home router"}])
    hub_helpers._save_user(ident, router.user)
    for service, name in (("NetSentinel/plugin", ident), ("NetSentinel/hardware", router.address)):
        keyring.set_password(service, name, password)
    page._rebuild_hub()
    page._start_poll_worker_inst(ident)
    return page._cards[ident]


def _device_page(page, router):
    from ui.pages.plugin_device_page import PluginDevicePage
    device_page = PluginDevicePage(page._cards[next(iter(page._cards))]._path, "Home router", "router",
                                   hw_ip=router.address)
    device_page.test_requested.connect(page._run_plugin)
    page.plugin_result.connect(device_page.update)
    return device_page


@pytest.mark.parametrize("where", ["card", "device page"])
def test_a_new_password_typed_into_the_field_is_the_one_that_is_used(page, router, where):
    """Both fields said "Saved". They saved it under the address, and every check went on with the
    old one, which the dialog had saved under the integration's own id."""
    card = _an_added_router(page, router, WRONG)
    device_page = _device_page(page, router)
    assert _until(lambda: not card._btn_update_cred.isHidden())
    if where == "card":
        card._pw_edit.setText(sim.PASSWORD)
        next(b for b in card.findChildren(QPushButton) if b.text() == "Save").click()
    else:
        device_page._cred_pw_edit.setText(sim.PASSWORD)
        device_page._cred_test_btn.click()
    assert _until(lambda: "3 clients" in _words(card))
    device_page.deleteLater()


def test_the_device_page_uses_what_was_typed_whatever_is_ticked(page, router):
    """With "Remember in OS Keychain" off, the page tested the old password and said nothing about it.
    The device is read every minute with the saved one: there is no other way to use one."""
    from PyQt6.QtWidgets import QCheckBox
    card = _an_added_router(page, router, WRONG)
    device_page = _device_page(page, router)
    assert _until(lambda: not card._btn_update_cred.isHidden())
    for box in device_page.findChildren(QCheckBox):
        box.setChecked(False)
    device_page._cred_pw_edit.setText(sim.PASSWORD)
    device_page._cred_test_btn.click()
    assert _until(lambda: "3 clients" in _words(card))
    device_page.deleteLater()


def test_a_password_that_the_keychain_does_not_take_is_not_tested(page, router, monkeypatch):
    """The test would use another one, and its answer would be about that."""
    card = _an_added_router(page, router, sim.PASSWORD)
    device_page = _device_page(page, router)
    assert _until(lambda: "3 clients" in _words(card))
    asked = []
    device_page.test_requested.connect(asked.append)

    def refuses(*_a):
        raise RuntimeError("the vault is locked")
    monkeypatch.setattr(keyring, "set_password", refuses)
    device_page._cred_pw_edit.setText("another one")
    device_page._cred_test_btn.click()
    said = device_page._cred_status.text()
    assert not asked and "could not be saved" in said and "not tested" in said, said
    assert device_page._cred_test_btn.isEnabled() and "Testing" not in device_page._cred_test_btn.text()
    device_page.deleteLater()


@pytest.mark.parametrize("where", ["card", "device page", "removed"])
def test_forget_removes_every_copy_of_the_password(page, router, where):
    """"Password removed." stood there while a second copy stayed in the keychain, and in use."""
    card = _an_added_router(page, router, sim.PASSWORD)
    assert _until(lambda: "3 clients" in _words(card))
    device_page = _device_page(page, router)
    if where == "card":
        next(b for b in card.findChildren(QPushButton) if b.text() == "Forget").click()
    elif where == "device page":
        device_page._cred_forget_btn.click()
    else:
        page._remove_plugin(card._instance_id)
    assert keyring.get_password("NetSentinel/plugin", card._instance_id) is None
    assert keyring.get_password("NetSentinel/hardware", router.address) is None
    device_page.deleteLater()


def test_a_failed_check_in_the_dialog_leaves_the_saved_password_alone(page, router, monkeypatch):
    """A typing error, then Cancel: the check had deleted the password that worked. Up to v2.9.1 the
    fields on the card and on the page saved it under the address alone, so that was the only copy."""
    card = _an_added_router(page, router, sim.PASSWORD)
    assert _until(lambda: "3 clients" in _words(card))
    keyring.delete_password("NetSentinel/plugin", card._instance_id)

    def mistyped(dlg):
        _fields(dlg)["Password"].setText(WRONG)
        next(b for b in dlg.findChildren(QPushButton) if b.text() == "Test && Add").click()
        assert _until(lambda: any(b.text() == "Retry" for b in dlg.findChildren(QPushButton)))
        dlg.reject()
        return dlg.result()
    monkeypatch.setattr(credential_dialog, "run_dialog", mistyped)
    card._btn_update_cred.click()

    assert keyring.get_password("NetSentinel/hardware", router.address) == sim.PASSWORD
    page._poll_workers[card._instance_id].trigger_now()
    assert _until(lambda: router.refused == 1 and "3 clients" in _words(card))


@pytest.mark.parametrize("plugin,older,client", [
    ("deco_plugin.py", "NetSentinel/mesh", "modules.deco_client.DecoMeshClient"),
    ("zte_plugin.py", "NetSentinel/modem", "modules.zte_client.ZteMC889Client"),
])
def test_the_dialog_checks_what_was_typed_and_leaves_no_trace(plugin, older, client, monkeypatch):
    """These two also look where the app saved the password years ago, and there first: after a change of
    the password the dialog checked the old one and called the new one wrong."""
    from ui.widgets.hub_card import _PluginConnectionTester
    monkeypatch.setitem(keyring.get_keyring()._store, (older, "192.168.68.1"), "the old one")
    before = dict(keyring.get_keyring()._store)
    used = []

    class Client:
        def __init__(self, host, password=""):
            used.append(password)

        def login(self, *password):
            used.extend(password)
            raise RuntimeError("wrong password")
    monkeypatch.setattr(client, Client)
    tester = _PluginConnectionTester(str(ROOT / "plugins" / plugin), "192.168.68.1", "the new one")
    answers = []
    tester.failure.connect(answers.append)
    tester.run()

    assert [u for u in used if u] == ["the new one"] and answers == ["wrong password"]
    assert keyring.get_keyring()._store == before


def test_the_app_never_locks_the_owner_out_of_his_router(page, router):
    """Someone changes the router's password, and the app runs on in the background. ASUS lets nobody in
    after five wrong passwords, until a factory reset. Every check, every network scan and every start
    of the app would try the old one again."""
    from ui.pages.hardware_integration_page import HardwareIntegrationPage
    card = _an_added_router(page, router, WRONG)
    device_page = _device_page(page, router)
    assert _until(lambda: not card._btn_update_cred.isHidden())
    assert router.refused == 1
    assert "not tried again" in _words(card) and "not tried again" in device_page._banner_lbl.text()
    device_page.deleteLater()
    for _scan in range(3):
        page.ask_routers_again()
        _until(lambda: False, seconds=0.3)
    page.closedown()
    for _start_of_the_app in range(2):
        later = HardwareIntegrationPage()
        _until(lambda: False, seconds=1.0)
        card = next(iter(later._cards.values()))
        assert "Authentication failed" in _words(card) and not card._btn_update_cred.isHidden()
        assert router.refused == 1
        if _start_of_the_app == 1:
            card._pw_edit.setText(sim.PASSWORD)
            next(b for b in card.findChildren(QPushButton) if b.text() == "Save").click()
            assert _until(lambda: "3 clients" in _words(card))
        later.closedown()
        later._tick_timer.stop()
        later.deleteLater()


def test_a_new_answer_is_never_replaced_by_the_one_from_the_last_run(page, router):
    """The last saved result is shown until the first answer. It was put there by a timer, so a busy
    window (every start of the app) handled the quick answer first, and then the old "refused" stood
    there, was saved again and kept the app from asking."""
    card = _an_added_router(page, router, WRONG)
    assert _until(lambda: not card._btn_update_cred.isHidden())
    page._stop_poll_worker(card._instance_id)
    hub_helpers.store_password(card._instance_id, router.address, sim.PASSWORD)
    page._start_poll_worker_inst(card._instance_id)
    time.sleep(3)                                       # the window is busy, the router is not
    _until(lambda: False, seconds=0.5)
    assert "3 clients" in _words(card)
    assert not hub_helpers._load_last_result(card._instance_id)["status"]["extra"].get("error")


def test_what_the_last_run_saw_is_not_called_new(page, router, monkeypatch):
    """After a night the card said "just now", and the check counted as one of today's."""
    from workers.plugin_polling_worker import PluginPollingWorker

    class NotYet(PluginPollingWorker):
        def run(self):
            pass
    card = _an_added_router(page, router, sim.PASSWORD)
    assert _until(lambda: "3 clients" in _words(card))
    page._stop_poll_worker(card._instance_id)
    saved = hub_helpers._load_last_result(card._instance_id)
    hub_helpers._save_last_result(card._instance_id, {**saved, "_ts": time.time() - 26 * 3600})
    checks = hub_helpers._load_health(card._instance_id)["success"]
    monkeypatch.setattr("ui.pages.hardware_integration_page.PluginPollingWorker", NotYet)
    page._rebuild_hub()
    page._start_poll_worker_inst(card._instance_id)
    card = page._cards[card._instance_id]
    _until(lambda: False, seconds=0.5)
    assert "3 clients" in _words(card) and card._ts_lbl.text() == "1 d ago"
    assert hub_helpers._load_health(card._instance_id)["success"] == checks


def test_after_an_hour_a_router_is_asked_again_by_itself():
    """What looked like a refusal can pass: a FRITZ!Box refuses everyone while it makes others wait."""
    from workers.plugin_polling_worker import PluginPollingWorker
    worker = PluginPollingWorker("router.py", "router")
    worker.hold(3600)
    assert worker.get_effective_interval() == 3600
    worker.trigger_now(by_user=False)
    assert not worker._trigger.is_set()
    worker.trigger_now()
    assert worker._trigger.is_set()
    worker.hold("not a number")
    assert worker.get_effective_interval() == 60
    worker.hold(10 ** 9)                        # Windows cannot wait for more than 49 days
    assert worker.get_effective_interval() <= threading.TIMEOUT_MAX


def test_the_card_names_the_address_of_this_router(page, router):
    card = _an_added_router(page, router, sim.PASSWORD)
    assert f"Password ({router.address}):" in [label.text() for label in card.findChildren(QLabel)]


def test_every_button_on_the_card_shows_its_sign(page, router):
    """The button that opens the plugin log was an empty box (RULE-QSS5: the padding of all buttons is
    wider than this one), under a message that says to look into the log."""
    from ui.styles import MAIN_STYLE, _suspend_repaints, get_app_qss
    card = _an_added_router(page, router, sim.PASSWORD)
    with _suspend_repaints():
        QApplication.instance().setStyleSheet(MAIN_STYLE + get_app_qss())
    try:
        card.resize(1100, 200)
        card.show()
        QApplication.processEvents()
        for button in card.findChildren(QPushButton):
            if not button.isHidden() and button.text():
                assert _ink_pixels(button) > 0, button.text()
    finally:
        with _suspend_repaints():
            QApplication.instance().setStyleSheet("")


@pytest.mark.parametrize("error, sentence", [
    ("NET: no answer from 192.168.178.1 (FritzConnectionException)",
     "Cannot reach the device — no answer from 192.168.178.1 (FritzConnectionException)"),
    ("ERR: The router answers, but it needs one more package for this: luci-mod-rpc. Install it on the "
     "router under System > Software.",
     "The router answers, but it needs one more package for this: luci-mod-rpc. Install it on the "
     "router under System > Software."),
])
def test_card_and_page_show_the_whole_sentence(error, sentence):
    """The card cut it after 80 letters, and both showed the letters that are meant for the app."""
    from ui.pages.plugin_device_page import PluginDevicePage
    result = {"info": {}, "status": {"extra": {"error": error}}, "clients": []}
    card = HubCard("/any/plugin.py", {"name": "Router", "type": "router", "ip": "192.168.1.1"}, None)
    card.update_result(result, 1.0)
    assert _words(card) == sentence
    device_page = PluginDevicePage(str(ROOT / "plugins" / "openwrt_plugin.py"), "Router", "router")
    device_page.update(result)
    assert device_page._banner_lbl.text() == sentence
    for widget in (card, device_page):
        widget.deleteLater()


def test_a_router_that_was_off_for_an_hour_is_checked_again(page):
    """An evening without power, and the integration was silent until the next start of the app."""
    hub_helpers._save_instances([{"id": "mine", "path": "/data/plugins/deco_plugin.py", "ip": "1.2.3.4", "name": "Deco"}])
    page._rebuild_hub()
    page._poll_workers["mine"] = worker = MagicMock()
    for _ in range(20):
        page._on_plugin_result("mine", {"status": {"extra": {"error": "NET: no answer"}}, "clients": []})
    assert page._poll_workers.get("mine") is worker
    worker.stop.assert_not_called()


def test_a_plugin_that_is_broken_is_stopped_and_says_so(page):
    hub_helpers._save_instances([{"id": "mine", "path": "/data/plugins/own_plugin.py", "ip": "1.2.3.4", "name": "Own"}])
    page._rebuild_hub()
    page._poll_workers["mine"] = worker = MagicMock()
    for _ in range(10):
        page._on_plugin_result("mine", {"status": {"extra": {"error": "ERR: list index out of range"}}, "clients": []})
    worker.stop.assert_called()
    card = page._cards["mine"]
    assert "Auto-disabled" in _words(card) and not card._btn_reenable.isHidden()
    card._btn_reenable.click()
    assert not hub_helpers._load_health("mine")["disabled"]


# ── The installed app cannot add a library ────────────────────────────────────

@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)


_OWN = """
HARDWARE_NAME, HARDWARE_TYPE, HARDWARE_IP = "x", "x", "x"
HARDWARE_NAME = "My router"
HARDWARE_TYPE = "router"
HARDWARE_IP = "192.168.1.1"
PYPI_PACKAGE = "no-such-library"
def get_info(): return {}
def get_status(): return {"extra": {"error": "DEPS: run: pip install no-such-library"}}
"""


def test_the_installed_app_names_the_library_and_does_not_add_the_plugin(page, installed, monkeypatch, tmp_path):
    monkeypatch.setattr("ui.pages.hardware_integration_page.PipInstallDialog", MagicMock(side_effect=AssertionError))
    own = tmp_path / "own_plugin.py"
    own.write_text(_OWN, encoding="utf-8")
    page._register_plugin(str(own))
    said = page._status_lbl.text()
    assert "no-such-library" in said and "does not contain" in said and "pip" not in said
    assert hub_helpers._load_instances() == []


@pytest.mark.parametrize("error", ["DEPS: Missing dependency — run: pip install no-such-library",
                                   "DEPS: No module named 'no-such-library'",
                                   "ImportError: pip install no-such-library"])
def test_the_installed_app_never_says_pip(error, installed):
    card = HubCard("/any/plugin.py", {"name": "Router", "type": "router", "ip": "192.168.1.1"}, None)
    card.update_result({"status": {"extra": {"error": error}}}, 1.0)
    assert "no-such-library" in _words(card) and "pip" not in _words(card)
    assert card._btn_install.isHidden()
    card.deleteLater()


def test_the_guide_for_a_plugin_of_ones_own_fits_the_installed_app(installed):
    from ui.pages import plugin_guide
    guide = plugin_guide.PluginGuide()
    text = " ".join(label.text() for label in guide.findChildren(QLabel))
    text += " ".join(getattr(w, "toPlainText", str)() for w in guide.findChildren(QLabel) + guide.findChildren(plugin_guide.QTextEdit))
    assert "requests and keyring" in text and "install with pip" not in text
    guide.deleteLater()


# ── A corrected plugin reaches the people who added it before ────────────────

def _an_old_copy(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "deco_plugin.py").write_text(text, encoding="utf-8")
    return folder / "deco_plugin.py"


@pytest.mark.parametrize("where", ["app data", "home"])
def test_a_copy_that_an_earlier_release_shipped_is_replaced(where, monkeypatch):
    """The app copies a plugin once. The mesh check of v2.4.0 (which node is offline) never ran for
    anybody who had added their Deco before it."""
    from modules import plugin_tools
    _forget_everything()
    folder = (get_app_data_dir() if where == "app data" else Path.home() / ".netsentinel") / "plugins"
    old = _an_old_copy(folder, "# the plugin as it was\n")
    monkeypatch.setattr(plugin_tools, "_load_hash_db", dict)      # the installed app has no hash list
    monkeypatch.setattr(hub_helpers, "_superseded_versions",
                        lambda: {"deco_plugin.py": [plugin_tools._file_hash(old)]})
    assert hub_helpers.refresh_stale_bundled_plugins() == ["deco_plugin.py"]
    assert old.read_bytes() == (ROOT / "plugins" / "deco_plugin.py").read_bytes()
    _forget_everything()


def test_a_plugin_that_its_owner_has_edited_stays_as_it_is(monkeypatch):
    from modules import plugin_tools
    _forget_everything()
    edited = _an_old_copy(get_app_data_dir() / "plugins", 'USERNAME = "anna"\n')
    monkeypatch.setattr(plugin_tools, "_load_hash_db", dict)
    assert hub_helpers.refresh_stale_bundled_plugins() == []
    assert edited.read_text(encoding="utf-8") == 'USERNAME = "anna"\n'
    _forget_everything()


def test_the_list_of_earlier_versions_is_real_and_grows_by_itself():
    sys.path.insert(0, str(ROOT / "tools"))
    from generate_plugin_hashes import remember_superseded
    known = json.loads((ROOT / "data" / "plugin_hashes_superseded.json").read_text(encoding="utf-8"))
    now = json.loads((ROOT / "data" / "plugin_hashes.json").read_text(encoding="utf-8"))
    assert known == hub_helpers._superseded_versions()
    assert len(known["deco_plugin.py"]) >= 4 and len(known["zte_plugin.py"]) >= 4
    assert not [name for name, hashes in known.items() if now[name] in hashes]
    grown = remember_superseded(now, {**now, "zte_plugin.py": "f" * 64}, known)
    assert grown["zte_plugin.py"] == known["zte_plugin.py"] + [now["zte_plugin.py"]]
    assert grown["deco_plugin.py"] == known["deco_plugin.py"]
