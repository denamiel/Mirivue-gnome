"""Regression: a move must not delete entries absent from its verified inventory."""
import errno
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mirivue_gtk4.core import file_moves


class LocalMoveManifestTests(unittest.TestCase):
    def test_destination_directory_sync_failure_retains_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, target = root / 'source', root / 'target'
            source.write_bytes(b'verified payload')
            real_rename = file_moves.rename_noreplace
            def rename(src, dst):
                if src == source:
                    raise OSError(errno.EXDEV, 'simulated cross-volume rename')
                real_rename(src, dst)
            with patch.object(file_moves, 'rename_noreplace', side_effect=rename), \
                 patch.object(file_moves, '_fsync_directory', side_effect=OSError(errno.EIO, 'flush failed')):
                warning = file_moves._move_one(source, target)
            self.assertTrue(warning)
            self.assertEqual(target.read_bytes(), b'verified payload')
            self.assertEqual(source.read_bytes(), b'verified payload')

    def test_new_file_after_publication_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, target = root / 'source', root / 'target'
            (source / 'nested').mkdir(parents=True)
            (source / 'nested' / 'copied.txt').write_text('copied')
            original_rename = file_moves.rename_noreplace

            def rename(src, dst):
                if src == source:
                    raise OSError(errno.EXDEV, 'simulated cross-volume rename')
                original_rename(src, dst)
                (source / 'nested' / 'late.txt').write_text('new data')

            with patch.object(file_moves, 'rename_noreplace', side_effect=rename):
                warning = file_moves._move_one(source, target)
            self.assertEqual((source / 'nested' / 'late.txt').read_text(), 'new data')
            self.assertTrue(warning)
            self.assertEqual((target / 'nested' / 'copied.txt').read_text(), 'copied')

    def test_entry_added_during_deletion_is_not_discovered_or_removed(self):
        import os
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, target = root / 'source', root / 'target'
            source.mkdir()
            (source / 'copied.txt').write_text('copied')
            original_rename = file_moves.rename_noreplace
            original_unlink = os.unlink

            def rename(src, dst):
                if src == source:
                    raise OSError(errno.EXDEV, 'simulated cross-volume rename')
                original_rename(src, dst)

            def unlink(path, *args, **kwargs):
                if path == 'copied.txt' and kwargs.get('dir_fd') is not None:
                    (source / 'late.txt').write_text('late data')
                return original_unlink(path, *args, **kwargs)

            with (patch.object(file_moves, 'rename_noreplace', side_effect=rename),
                  patch.object(os, 'unlink', side_effect=unlink)):
                warning = file_moves._move_one(source, target)
            self.assertEqual((source / 'late.txt').read_text(), 'late data')
            self.assertEqual((target / 'copied.txt').read_text(), 'copied')
            self.assertTrue(warning)

    def test_replaced_original_after_publication_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, target = root / 'source', root / 'target'
            source.mkdir()
            (source / 'copied.txt').write_text('copied')
            original_rename = file_moves.rename_noreplace

            def rename(src, dst):
                if src == source:
                    raise OSError(errno.EXDEV, 'simulated cross-volume rename')
                original_rename(src, dst)
                (source / 'copied.txt').unlink()
                (source / 'copied.txt').write_text('replacement')

            with patch.object(file_moves, 'rename_noreplace', side_effect=rename):
                warning = file_moves._move_one(source, target)
            self.assertEqual((source / 'copied.txt').read_text(), 'replacement')
            self.assertEqual((target / 'copied.txt').read_text(), 'copied')
            self.assertTrue(warning)

    def test_unchanged_tree_is_removed_after_verified_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, target = root / 'source', root / 'target'
            (source / 'nested').mkdir(parents=True)
            (source / 'nested' / 'copied.txt').write_text('copied')
            (source / 'link').symlink_to('absent')
            original_rename = file_moves.rename_noreplace

            def rename(src, dst):
                if src == source:
                    raise OSError(errno.EXDEV, 'simulated cross-volume rename')
                original_rename(src, dst)

            with patch.object(file_moves, 'rename_noreplace', side_effect=rename):
                warning = file_moves._move_one(source, target)
            self.assertFalse(warning)
            self.assertFalse(source.exists())
            self.assertEqual((target / 'nested' / 'copied.txt').read_text(), 'copied')
            self.assertTrue((target / 'link').is_symlink())


if __name__ == '__main__':
    unittest.main()
