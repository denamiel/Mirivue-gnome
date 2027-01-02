"""Real non-root access-denied, empty and readable directory integration."""
import os
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gtk, Gio, GLib
from mirivue_gtk4.app import MirivueWindow
from mirivue_gtk4.backend import State
from mirivue_gtk4.i18n import tr
from mirivue_gtk4 import admin_access


def until(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        if condition():
            return
        time.sleep(.01)
    raise AssertionError('Directory UI transition did not finish')


@unittest.skipIf(os.geteuid() == 0, 'Permission-denied test requires a non-root session')
class DirectoryAccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Gtk.init()
        cls.app = Adw.Application(application_id='org.pdenams.Mirivue.DirectoryAccessTests',
                                  flags=Gio.ApplicationFlags.NON_UNIQUE)
        cls.app.register(None)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.empty = self.root / 'empty'
        self.empty.mkdir()
        self.visible = self.root / 'visible'
        self.visible.mkdir()
        (self.visible / 'visible.txt').write_text('synthetic')
        foreign = os.environ.get('MIRIVUE_ACCESS_FIXTURE')
        self.own = foreign is None
        self.denied = Path(foreign) if foreign else self.root / 'denied'
        if self.own:
            self.denied.mkdir()
            (self.denied / 'protected.txt').write_text('synthetic')
            self.denied.chmod(0)
        else:
            self.assertNotEqual(self.denied.stat().st_uid, os.geteuid())
        self.assertTrue(self.denied.is_dir())
        with self.assertRaises(PermissionError):
            with os.scandir(self.denied):
                pass
        self.state = State(self.root / 'state')
        self.state.settings.update(startup='custom', startup_path=str(self.empty),
                                   hide_on_start=False, thumbnails=False)
        self.window = MirivueWindow(self.app, state=self.state)
        self.window.present()
        until(lambda: not self.window.active.loading_details.get_visible())

    def tearDown(self):
        for window in list(self.app.get_windows()):
            if isinstance(window, MirivueWindow):
                window.shutdown()
            else:
                window.destroy()
        until(lambda: not self.app.get_windows())
        if self.own:
            self.denied.chmod(0o700)
        self.temp.cleanup()

    def assert_denied(self, pane):
        until(lambda: pane.directory_banner.get_revealed())
        self.assertEqual(pane.directory_error, tr('Autorisation requise'))
        self.assertEqual(pane.directory_banner.get_title(), tr('Autorisation requise'))
        self.assertEqual(pane.panel_count.get_label(), tr('Autorisation requise'))
        self.assertEqual(pane.panel_free.get_label(), '—')
        self.assertFalse(pane.loading_details.get_visible())
        self.assertEqual(pane.store.get_n_items(), 0)
        self.assertIsNone(pane.monitor)

    def assert_empty(self, pane):
        until(lambda: not pane.loading_details.get_visible())
        self.assertIsNone(pane.directory_error)
        self.assertFalse(pane.directory_banner.get_revealed())
        self.assertEqual(pane.store.get_n_items(), 0)
        self.assertNotEqual(pane.panel_count.get_label(), tr('Autorisation requise'))

    def test_local_denied_is_not_empty_and_other_pane_preserved(self):
        pane = self.window.active
        self.assert_empty(pane)
        self.window.toggle_split()
        other = self.window.active
        self.assertIsNot(other, pane)
        other.open(self.visible)
        until(lambda: not other.loading_details.get_visible() and other.store.get_n_items() == 1)
        pane.open(self.denied)
        denied_generation = pane.generation
        self.assert_denied(pane)
        self.assertIsNone(other.directory_error)
        self.assertEqual(other.store.get_item(0).name, 'visible.txt')
        pane.open(self.empty)
        self.assert_empty(pane)
        # A late callback from a previous failed listing cannot replace this view.
        pane.finish_directory_error(denied_generation, PermissionError('synthetic stale error'))
        self.assert_empty(pane)
        pane.open(self.visible)
        until(lambda: pane.store.get_n_items() == 1 and not pane.loading_details.get_visible())
        self.assertIsNone(pane.directory_error)

    def test_real_gio_error_is_persistent_and_clears_on_navigation(self):
        pane = self.window.active
        pane.open_remote(Gio.File.new_for_path(str(self.denied)))
        until(lambda: pane.remote_model is not None and not pane.remote_model.is_loading()
              and pane.remote_model.get_error() is not None)
        self.assertTrue(pane.remote_model.get_error().matches(
            Gio.io_error_quark(), Gio.IOErrorEnum.PERMISSION_DENIED))
        self.assert_denied(pane)
        self.assertFalse(pane.remote_can_write)
        pane.open_remote(Gio.File.new_for_path(str(self.empty)))
        until(lambda: pane.remote_model is not None and not pane.remote_model.is_loading())
        self.assert_empty(pane)
        pane.open_remote(Gio.File.new_for_path(str(self.visible)))
        until(lambda: pane.remote_model is not None and not pane.remote_model.is_loading()
              and pane.store.get_n_items() == 1)
        self.assertIsNone(pane.directory_error)
        self.assertEqual(pane.store.get_item(0).name, 'visible.txt')

    def test_native_handoff_requires_explicit_confirmation_and_current_denial(self):
        pane = self.window.active
        with patch.object(admin_access, 'available', return_value=True), patch.object(admin_access, 'launch') as launch:
            pane.open(self.denied)
            self.assert_denied(pane)
            self.assertEqual(pane.directory_banner.get_button_label(), tr('Ouvrir dans Fichiers (administrateur)'))
            launch.assert_not_called()
            dialog = pane.open_admin_external()
            self.assertEqual(dialog.get_default_response(), 'cancel')
            self.assertEqual(dialog.get_close_response(), 'cancel')
            dialog.close()
            launch.assert_not_called()
            dialog = pane.open_admin_external()
            dialog.emit('response', 'open')
            dialog.force_close()
            launch.assert_called_once_with(self.denied)
            self.assert_denied(pane)
            self.assertIsNone(pane.remote_file)
            self.assertFalse(any(admin_access.is_admin_uri(str(value)) for value in pane.history))
            launch.reset_mock()
            dialog = pane.open_admin_external()
            pane.open(self.empty)
            self.assert_empty(pane)
            dialog.emit('response', 'open')
            dialog.force_close()
            launch.assert_not_called()
            self.assertIsNone(pane.directory_admin_candidate)
            self.assertFalse(pane.directory_banner.get_button_label())

    def test_admin_uri_not_mounted_or_transferred_by_regular_navigation(self):
        pane = self.window.active
        blocked = Gio.File.new_for_uri('admin:///root')
        original = pane.folder
        generation = pane.generation
        with patch.object(admin_access, 'launch') as launch:
            self.window.navigate_file(pane, blocked)
            self.window.open_gio_location(blocked, pane)
            pane.open_remote(blocked)
            self.assertIsNone(self.window.new_tab(blocked))
            self.assertIsNone(self.window.gio_transfer([blocked], Gio.File.new_for_path(str(self.empty))))
            self.assertIsNone(self.window.gio_transfer([Gio.File.new_for_path(str(self.visible))], blocked))
            launch.assert_not_called()
        self.assertEqual(pane.folder, original)
        self.assertEqual(pane.generation, generation)
        self.assertIsNone(pane.remote_file)


class AdminUriTests(unittest.TestCase):
    def test_uri_escaping_and_local_path(self):
        from urllib.parse import unquote
        folder = Path('/tmp/Dossier #?%é')
        uri = admin_access.command_for(folder)
        self.assertTrue(uri.startswith('admin:///'))
        self.assertIn('%23', uri)
        self.assertIn('%3F', uri)
        self.assertIn('%25', uri)
        self.assertEqual(unquote(uri[len('admin://'):]), str(folder))
        self.assertTrue(admin_access.is_admin_uri(uri))
        self.assertTrue(admin_access.is_admin_uri('ADMIN:///root'))
        self.assertFalse(admin_access.is_admin_uri('sftp://server/admin'))
        with self.assertRaises(ValueError):
            admin_access.command_for(Path('relative'))
