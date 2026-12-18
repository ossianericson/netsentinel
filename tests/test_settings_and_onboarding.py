"""
Tests for ui/pages/settings_page.py.

Covers:
  SettingsPage:
    • Constructs without errors
    • Theme buttons are present (one per theme)
    • Active theme button has filled ACCENT style
    • Inactive theme buttons have outline style
    • _on_theme applies live via apply_theme
    • _on_theme updates the status label
    • Compact-row checkbox persists to QSettings
    • Tooltip checkbox persists to QSettings
    • _build_shortcuts_card returns a QFrame
    • SettingsPage has objectName "contentArea"
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

pytest.importorskip("PyQt6.QtWidgets")


# ---------------------------------------------------------------------------
# Module imports
# ---------------------------------------------------------------------------
from ui.pages.settings_page import SettingsPage
import ui.styles as _styles


# ===========================================================================
# SettingsPage tests
# ===========================================================================

class TestSettingsPage:

    def setup_method(self):
        self.page = SettingsPage()

    def test_constructs_without_error(self):
        assert self.page is not None

    def test_object_name(self):
        assert self.page.objectName() == "contentArea"

    def test_theme_swatches_present(self):
        assert len(self.page._theme_swatches) == len(_styles.THEMES)

    def test_all_theme_names_have_swatches(self):
        for name in _styles.THEMES:
            assert name in self.page._theme_swatches

    def test_active_theme_swatch_has_accent_border(self):
        active = _styles.get_active_theme_name()
        sw = self.page._theme_swatches[active]
        own_accent = _styles.THEMES[active]["ACCENT"]
        assert own_accent in sw.styleSheet()

    def test_inactive_theme_swatch_has_border_style(self):
        active = _styles.get_active_theme_name()
        for name, sw in self.page._theme_swatches.items():
            if name != active:
                assert "border" in sw.styleSheet()
                break

    def test_on_theme_calls_apply_theme(self):
        """_on_theme routes through apply_theme(), never paired with
        set_active_theme_name (apply_theme already persists)."""
        target = [n for n in _styles.THEMES][0]
        with patch("ui.styles.apply_theme") as mock_apply, \
             patch("ui.styles.set_active_theme_name") as mock_save:
            self.page._on_theme(target)
            mock_apply.assert_called_once_with(target)
            mock_save.assert_not_called()

    def test_on_theme_updates_status_label(self):
        target = [n for n in _styles.THEMES][0]
        self.page._on_theme(target)
        assert target in self.page._theme_status_lbl.text()
        assert "applied" in self.page._theme_status_lbl.text().lower()

    def test_compact_rows_checkbox_exists(self):
        assert self.page._chk_compact is not None

    def test_tooltip_checkbox_exists(self):
        assert self.page._chk_tooltips is not None

    def test_compact_rows_persists(self):
        with patch("ui.pages.settings_page.QSettings") as mock_qs_cls:
            mock_qs = MagicMock()
            mock_qs_cls.return_value = mock_qs
            self.page._on_compact_toggled(False)
        mock_qs.setValue.assert_called_once_with("display/compact_rows", False)

    def test_tooltip_persists(self):
        with patch("ui.pages.settings_page.QSettings") as mock_qs_cls:
            mock_qs = MagicMock()
            mock_qs_cls.return_value = mock_qs
            self.page._on_tooltip_toggled(True)
        mock_qs.setValue.assert_called_once_with("display/tooltips_enabled", True)

    def test_shortcuts_card_has_rows(self):
        # Build the card and verify it doesn't crash and produces a QFrame
        from PyQt6.QtWidgets import QFrame
        card = self.page._build_shortcuts_card()
        assert isinstance(card, QFrame)

    def test_internet_plan_card_builds(self):
        from PyQt6.QtWidgets import QFrame
        card = self.page._build_internet_plan_card()
        assert isinstance(card, QFrame)
        assert self.page._plan_cap_spin is not None

    def test_monthly_cap_persists(self):
        with patch("ui.pages.settings_page.QSettings") as mock_qs_cls:
            mock_qs = MagicMock()
            mock_qs_cls.return_value = mock_qs
            self.page._on_monthly_cap_changed(500.0)
        mock_qs.setValue.assert_called_once_with("traffic/monthly_cap_gb", 500.0)

    def test_vendor_lookup_checkbox_exists(self):
        """F-60: Devices page help text claims vendor resolution needs 'no
        internet call needed', but there was no way to actually suppress the
        online macvendors.com fallback. Settings must expose a real toggle."""
        assert self.page._chk_vendor_online is not None

    def test_vendor_lookup_checkbox_defaults_checked(self):
        """Default True preserves today's behaviour (RULE-EXP1) -- the
        online fallback stays on unless the user opts out."""
        assert self.page._chk_vendor_online.isChecked() is True

    def test_vendor_lookup_persists(self):
        with patch("ui.pages.settings_cards.QSettings") as mock_qs_cls:
            mock_qs = MagicMock()
            mock_qs_cls.return_value = mock_qs
            self.page._on_vendor_lookup_toggled(False)
        mock_qs.setValue.assert_called_once_with("privacy/mac_vendor_online_lookup", False)

    def test_refresh_theme_does_not_raise(self):
        """Regression: refresh_theme() called _refresh_theme_buttons(), a method
        that does not exist — reachable today via the accent live-apply path
        (accent swatch -> apply_accent_override -> theme_changed -> dashboard
        fans refresh_theme() out to every stack page)."""
        self.page.refresh_theme()
