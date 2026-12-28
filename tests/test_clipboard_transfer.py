import tempfile
import unittest
from pathlib import Path

from mirivue_gtk4.clipboard_transfer import (
    encode_files,
    decode_files,
    unique_destination,
)


class ClipboardTransferTests(unittest.TestCase):
    def test_cut_round_trip_with_spaces_and_unicode(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / 'été 1.txt', Path(directory) / 'un dossier']
            self.assertEqual(decode_files(encode_files(paths, True)), (paths, True))

    def test_reject_text_and_ignore_remote_files(self):
        with self.assertRaises(ValueError):
            decode_files(b'/home/test.txt')
        self.assertEqual(
            decode_files(b'copy\nhttps://example.org/file\nfile:///tmp/a\n'), ([Path('/tmp/a')], False)
        )

    def test_rename_conflicting_file_and_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'a.txt').write_text('old')
            (root / 'a — copie.txt').write_text('other')
            (root / 'folder').mkdir()
            self.assertEqual(unique_destination(root / 'a.txt').name, 'a — copie 2.txt')
            self.assertEqual(unique_destination(root / 'folder').name, 'folder — copie')



if __name__ == '__main__':
    unittest.main()
