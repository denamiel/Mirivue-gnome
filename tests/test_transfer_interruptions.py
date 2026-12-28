"""Regression tests for interrupted transfers and grouped job completion."""
import errno
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from mirivue_gtk4.backend import JobQueue
from mirivue_gtk4.core import file_moves
from mirivue_gtk4.core.undo import UndoManager, individual_records


class LocalReplacementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'incoming.txt'
        self.target = self.root / 'target.txt'
        self.source.write_bytes(b'new')
        self.target.write_bytes(b'old')

    def test_move_replaces_and_removes_source(self):
        original_inode = self.source.stat().st_ino
        self.assertEqual(file_moves.replace_one(self.source, self.target), '')
        self.assertEqual(self.target.read_bytes(), b'new')
        self.assertFalse(self.source.exists())
        self.assertEqual(self.target.stat().st_ino, original_inode)

    def test_same_volume_replace_does_not_allocate_a_staged_copy(self):
        original_inode = self.source.stat().st_ino
        with patch.object(file_moves, 'move_one', side_effect=OSError(errno.ENOSPC, 'no room for copy')) as copy:
            self.assertEqual(file_moves.replace_one(self.source, self.target), '')
            copy.assert_not_called()
        self.assertEqual(self.target.stat().st_ino, original_inode)
        self.assertEqual(self.target.read_bytes(), b'new')
        self.assertFalse(self.source.exists())

    def test_cross_volume_replace_still_stages_and_keeps_source_if_full(self):
        with patch.object(file_moves.os, 'replace', side_effect=OSError(errno.EXDEV, 'cross volume')), \
             patch.object(file_moves, 'move_one', side_effect=OSError(errno.ENOSPC, 'no room for copy')) as copy:
            with self.assertRaises(OSError) as failure:
                file_moves.replace_one(self.source, self.target)
            self.assertEqual(failure.exception.errno, errno.ENOSPC)
            copy.assert_called_once()
        self.assertEqual(self.target.read_bytes(), b'old')
        self.assertEqual(self.source.read_bytes(), b'new')

    def test_real_cross_volume_replacement_preserves_data(self):
        candidate = Path('/dev/shm')
        if not candidate.is_dir() or candidate.stat().st_dev == self.source.stat().st_dev:
            self.skipTest('Deux volumes de test distincts indisponibles')
        with tempfile.TemporaryDirectory(dir=candidate) as folder:
            target = Path(folder) / 'target.txt'
            target.write_bytes(b'old')
            self.assertEqual(file_moves.replace_one(self.source, target), '')
            self.assertEqual(target.read_bytes(), b'new')
            self.assertFalse(self.source.exists())
            self.assertEqual(list(Path(folder).iterdir()), [target])

    def test_replace_rejects_two_names_of_same_inode(self):
        self.target.unlink()
        os.link(self.source, self.target)
        with self.assertRaises(ValueError):
            file_moves.replace_one(self.source, self.target)
        self.assertEqual(self.source.read_bytes(), b'new')
        self.assertEqual(self.target.read_bytes(), b'new')

    def test_destination_modified_before_native_rename_is_retained(self):
        real_snapshot = file_moves.tree_snapshot
        observed_source = 0
        def snapshot(path, *args, **kwargs):
            nonlocal observed_source
            value = real_snapshot(path, *args, **kwargs)
            if Path(path) == self.source:
                observed_source += 1
                if observed_source == 2:
                    self.target.write_bytes(b'other writer')
            return value
        with patch.object(file_moves, 'tree_snapshot', side_effect=snapshot), self.assertRaises(OSError):
            file_moves.replace_one(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b'other writer')
        self.assertEqual(self.source.read_bytes(), b'new')

    def test_copy_replaces_and_preserves_source(self):
        self.assertEqual(file_moves.replace_one(self.source, self.target, copy_only=True), '')
        self.assertEqual(self.target.read_bytes(), b'new')
        self.assertEqual(self.source.read_bytes(), b'new')

    def test_atomic_publish_failure_keeps_both_files(self):
        with patch.object(file_moves.os, 'replace', side_effect=OSError('publish failed')):
            with self.assertRaisesRegex(OSError, 'publish failed'):
                file_moves.replace_one(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b'old')
        self.assertEqual(self.source.read_bytes(), b'new')
        self.assertEqual(set(self.root.iterdir()), {self.source, self.target})

    def test_does_not_destroy_modified_destination(self):
        # Exercise the staged branch explicitly: native rename no longer
        # invokes move_one on the same volume.
        original = file_moves.move_one
        original_replace = os.replace
        def cross_volume(source, target):
            if Path(source) == self.source:
                raise OSError(errno.EXDEV, 'simulated cross-volume rename')
            return original_replace(source, target)
        def changed(*args, **kwargs):
            value = original(*args, **kwargs)
            self.target.write_bytes(b'other writer')
            return value
        with patch.object(file_moves.os, 'replace', side_effect=cross_volume), \
             patch.object(file_moves, 'move_one', side_effect=changed), self.assertRaises(OSError):
            file_moves.replace_one(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b'other writer')
        self.assertEqual(self.source.read_bytes(), b'new')

    def test_late_source_change_after_commit_is_retained(self):
        original = os.replace
        def replace_and_change(source, target):
            original(source, target)
            self.source.write_bytes(b'late modification')
        with patch.object(file_moves.os, 'replace', side_effect=replace_and_change):
            warning = file_moves.replace_one(self.source, self.target)
        self.assertTrue(warning)
        self.assertEqual(self.target.read_bytes(), b'new')
        self.assertEqual(self.source.read_bytes(), b'late modification')

    def test_process_killed_before_commit_keeps_old_target(self):
        script = """import os, signal, sys
from pathlib import Path
from unittest.mock import patch
from mirivue_gtk4.core.file_moves import replace_one
original = os.replace
def kill_before_commit(source, target):
    if Path(target) == Path(sys.argv[2]):
        os.kill(os.getpid(), signal.SIGKILL)
    original(source, target)
with patch('os.replace', side_effect=kill_before_commit):
    replace_one(sys.argv[1], sys.argv[2])
"""
        result = subprocess.run([sys.executable, '-c', script, str(self.source), str(self.target)], timeout=15)
        self.assertEqual(result.returncode, -9)
        self.assertEqual(self.target.read_bytes(), b'old')
        self.assertEqual(self.source.read_bytes(), b'new')

    def test_companion_conflict_retains_original_files(self):
        source = self.root / 'incoming.mkv'
        target = self.root / 'target.mkv'
        source.write_bytes(b'new')
        target.write_bytes(b'old')
        source_side = Path(str(source) + '.xmp')
        target_side = Path(str(target) + '.xmp')
        source_side.write_text('new sidecar')
        target_side.write_text('old sidecar')
        with self.assertRaises(FileExistsError):
            file_moves.replace_one(source, target)
        self.assertEqual(target.read_bytes(), b'old')
        self.assertEqual(target_side.read_text(), 'old sidecar')
        self.assertEqual(source.read_bytes(), b'new')
        self.assertEqual(source_side.read_text(), 'new sidecar')

    def test_companion_moved_with_file(self):
        source = self.root / 'incoming.mkv'
        target = self.root / 'target.mkv'
        source.write_bytes(b'new')
        target.write_bytes(b'old')
        source_side = Path(str(source) + '.xmp')
        target_side = Path(str(target) + '.xmp')
        source_side.write_text('sidecar')
        self.assertEqual(file_moves.replace_one(source, target), '')
        self.assertEqual(target.read_bytes(), b'new')
        self.assertEqual(target_side.read_text(), 'sidecar')
        self.assertFalse(source.exists())
        self.assertFalse(source_side.exists())


class GIOCrossVolumeTests(unittest.TestCase):
    def test_killed_cross_volume_move_never_publishes_partial_file(self):
        try:
            from gi.repository import Gio  # noqa: F401
        except ImportError:
            self.skipTest('GIO absent')
        with tempfile.TemporaryDirectory() as source_dir:
            source_dir = Path(source_dir)
            different = next((p for p in (Path('/dev/shm'), Path.cwd()) if p.is_dir()
                              and os.access(p, os.W_OK) and p.stat().st_dev != source_dir.stat().st_dev), None)
            if different is None:
                self.skipTest('Deux volumes de test distincts indisponibles')
            with tempfile.TemporaryDirectory(dir=different) as dest_dir:
                dest_dir = Path(dest_dir)
                source = source_dir / 'source.bin'
                data = b'a' * (8 * 1024 * 1024)
                source.write_bytes(data)
                script = """import os, signal, sys
from gi.repository import Gio
from mirivue_gtk4.core.gio_backend import transfer
source = Gio.File.new_for_path(sys.argv[1])
dest = Gio.File.new_for_path(sys.argv[2])
def progress(done, total):
    if 0 < done < total:
        os.kill(os.getpid(), signal.SIGKILL)
transfer([source], dest, move=True, progress=progress)
"""
                result = subprocess.run([sys.executable, '-c', script, str(source), str(dest_dir)], timeout=20)
                self.assertEqual(result.returncode, -9)
                self.assertEqual(source.read_bytes(), data)
                self.assertFalse((dest_dir / source.name).exists())
                normal = """import sys
from gi.repository import Gio
from mirivue_gtk4.core.gio_backend import transfer
result = transfer([Gio.File.new_for_path(sys.argv[1])], Gio.File.new_for_path(sys.argv[2]), move=True)
assert not result[0][2], result[0][2]
"""
                subprocess.run([sys.executable, '-c', normal, str(source), str(dest_dir)], timeout=20, check=True)
                self.assertFalse(source.exists())
                self.assertEqual((dest_dir / source.name).read_bytes(), data)


class JobCompletionTests(unittest.TestCase):
    def test_worker_finished_but_pending_result_locks_undo(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dest = root / 'dest'
            dest.mkdir()
            paths = [root / 'one.txt', root / 'two.txt']
            for path in paths:
                path.write_text(path.name)
            manager, jobs = UndoManager(), JobQueue()
            second = threading.Event()
            self.addCleanup(jobs.close)
            def work(path, cancelled, report):
                if path == paths[1]:
                    self.assertTrue(second.wait(5))
                target = dest / path.name
                file_moves.move_one(path, target, copy_only=True)
                return {'undo_entry': manager.prepare_record(path, target, True)}
            job = jobs.submit('Copie', paths, work, False)
            _, _, result, error = jobs.events.get(timeout=5)
            self.assertIsNone(error)
            manager.record_prepared(result['undo_entry'], group=id(job))
            job.result_applied()
            second.set()
            deadline = time.monotonic() + 5
            while job.state in ('queued', 'running') and time.monotonic() < deadline:
                time.sleep(.001)
            self.assertEqual(job.state, 'done')
            self.assertTrue(job.busy, 'last result has not been applied by the GUI')
            self.assertEqual(len(individual_records(manager.undo_stack[-1])), 1)
            _, _, result, error = jobs.events.get(timeout=5)
            self.assertIsNone(error)
            manager.record_prepared(result['undo_entry'], group=id(job))
            job.result_applied()
            self.assertFalse(job.busy)
            self.assertEqual(len(individual_records(manager.undo_stack[-1])), 2)
            manager.undo()
            self.assertFalse(any((dest / p.name).exists() for p in paths))
            manager.redo()
            self.assertTrue(all((dest / p.name).exists() for p in paths))
