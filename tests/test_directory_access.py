"""Real non-root access-denied, empty and readable directory integration."""
import os
import tempfile
import time
import unittest
from pathlib import Path

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gtk, Gio, GLib
from mirivue_gtk4.app import MirivueWindow
from mirivue_gtk4.backend import State
from mirivue_gtk4.i18n import tr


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
