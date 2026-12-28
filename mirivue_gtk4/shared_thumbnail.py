from pathlib import Path

from gi.repository import Gio, GLib


def shared_thumbnail(path):
    """Read the desktop cache only when GIO validates the source metadata."""
    try:
        info = Gio.File.new_for_path(str(path)).query_info(
            "thumbnail::path,thumbnail::is-valid", Gio.FileQueryInfoFlags.NONE, None
        )
        if info.get_attribute_boolean(Gio.FILE_ATTRIBUTE_THUMBNAIL_IS_VALID):
            cached = info.get_attribute_byte_string(Gio.FILE_ATTRIBUTE_THUMBNAIL_PATH)
            if cached and Path(cached).is_file():
                return cached
    except GLib.Error:
        pass
    return ""
