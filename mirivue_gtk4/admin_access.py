"""Explicit native handoff only; no elevated GIO I/O inside Mirivue."""

import os
import shutil
from pathlib import Path
from gi.repository import Gio
from .i18n import tr

MESSAGE = 'Les emplacements administrateur s’ouvrent uniquement dans Fichiers.'


def is_admin_uri(uri):
    return isinstance(uri, str) and uri.partition(':')[0].casefold() == 'admin'


def is_admin_file(file):
    return is_admin_uri(file.get_uri())


def command_for(folder):
    """Use Gio's file-URI escaping; never interpret a filename as an option."""
    folder = Path(folder)
    if not folder.is_absolute():
        raise ValueError(tr('Un chemin absolu est requis.'))
    uri = Gio.File.new_for_path(str(folder)).get_uri()
    if not uri.startswith('file:///'):
        raise ValueError(tr('Un dossier local est requis.'))
    return 'admin:' + uri[len('file:'):]


def available():
    return (os.geteuid() != 0 and shutil.which('nautilus') is not None
            and 'admin' in Gio.Vfs.get_default().get_supported_uri_schemes())


def launch(folder):
    """Only invoked after the explicit banner confirmation. Nautilus handles Polkit."""
    executable = shutil.which('nautilus')
    if not executable or not available():
        raise OSError(tr('Fichiers ou le service administrateur de GNOME est indisponible.'))
    return Gio.Subprocess.new([executable, '--new-window', command_for(folder)],
                              Gio.SubprocessFlags.NONE)
