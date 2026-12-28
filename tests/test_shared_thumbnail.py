"""Exercise the actual GIO cache reader with an isolated XDG cache."""

import os
import subprocess
import sys
import tempfile
import unittest


class SharedThumbnailTest(unittest.TestCase):
    def test_new_png_with_old_metadata_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run([sys.executable, '-c', """
from pathlib import Path
import hashlib, os
from PIL import Image, PngImagePlugin
from mirivue_gtk4.shared_thumbnail import shared_thumbnail

root = Path(os.environ['XDG_CACHE_HOME'])
source = root / 'été 1.png'
image = Image.new('RGB', (8, 8))
image.save(source)
uri = source.as_uri()
cache = root / 'thumbnails' / 'large'
cache.mkdir(parents=True)
target = cache / (hashlib.md5(uri.encode()).hexdigest() + '.png')
os.utime(source, (1000000000, 1000000000))
for stamp, expected in [(999999999, ''), (1000000000, str(target))]:
    meta = PngImagePlugin.PngInfo()
    meta.add_text('Thumb::URI', uri)
    meta.add_text('Thumb::MTime', str(stamp))
    image.save(target, pnginfo=meta)
    actual = shared_thumbnail(source)
    if actual != expected:
        raise AssertionError((stamp, actual, expected))
"""], env=dict(os.environ, XDG_CACHE_HOME=root), check=True)
