"""Verify network transfer integrity in a disposable GH Actions container."""
import hashlib
import os
import runpy
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from mirivue_gtk4.core import gio_backend

Gnome = runpy.run_path(str(Path(__file__).with_name("check-linux-integrations.py")))["Gnome"]

protocol = sys.argv[1]
if protocol == "smb":
    url = "smb://127.0.0.1/mirivue/"
    directory = Path("/tmp/validation-smb")
else:
    directory = Path.home() / "validation-ssh"
    url = f"sftp://validation@127.0.0.1{directory}/"

backend = Gnome()
ports = "139,445" if protocol == "smb" else "22"
rule = ["OUTPUT", "-o", "lo", "-p", "tcp", "-m", "multiport", "--dports", ports,
        "-j", "REJECT", "--reject-with", "tcp-reset"]

def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()

def remote_file(name):
    for attempt in range(80):
        try:
            mount = backend.mount_share(url)
            mount.query_info("standard::type", backend.gio.FileQueryInfoFlags.NONE, None)
            return mount.get_child(name)
        except backend.glib.Error as error:
            # The deliberately disconnected GVfs backend can be closing or
            # unmounting when the next independent fixture mounts its share.
            # Retry only this read-only setup, not the tested transfer.
            transient = [getattr(backend.gio.IOErrorEnum, name) for name in
                         ('NOT_MOUNTED', 'CLOSED', 'CONNECTION_CLOSED', 'NOT_CONNECTED')
                         if hasattr(backend.gio.IOErrorEnum, name)]
            if attempt == 79 or not any(error.matches(backend.gio.io_error_quark(), code) for code in transient):
                raise
            time.sleep(0.1)

def verify(upload, mode, fraction):
    with tempfile.TemporaryDirectory() as folder:
        local_dir = Path(folder)
        filename = "qualification.bin"
        source_path = (local_dir if upload else directory) / filename
        target_path = (directory if upload else local_dir) / filename
        target_path.unlink(missing_ok=True)
        source_path.write_bytes(os.urandom(48 * 1024 * 1024))
        original = digest(source_path)
        if mode not in ("copy", "move_new"):
            target_path.write_bytes(b"ancienne destination")
            previous = digest(target_path)
        local = backend.gio.File.new_for_path(str(local_dir / filename))
        remote = remote_file(filename)
        source, target = (local, remote) if upload else (remote, local)
        initial_stages = set(target_path.parent.glob(".mirivue-transfer-*"))
        interrupted = []
        fault_errors = []
        complete = threading.Event()
        threshold = round(source_path.stat().st_size * fraction)

        def disconnect():
            try:
                while not complete.wait(0.01):
                    for stage in set(target_path.parent.glob(".mirivue-transfer-*")) - initial_stages:
                        try:
                            written = stage.stat().st_size
                        except FileNotFoundError:
                            continue
                        if threshold <= written < source_path.stat().st_size:
                            subprocess.run(["sudo", "-n", "iptables", "-I", *rule], check=True, timeout=10)
                            interrupted.append(written)
                            return
            except Exception as error:
                fault_errors.append(error)

        watcher = threading.Thread(target=disconnect)
        watcher.start()
        transfer_error = None
        try:
            if mode in ("copy", "move_new"):
                result = gio_backend.transfer([source], target.get_parent(), move=mode == "move_new")
                if result[0][2]:
                    raise IOError(result[0][2])
            else:
                gio_backend.replace(source, target, move=mode == "move")
        except (backend.glib.Error, OSError) as error:
            transfer_error = error
        finally:
            complete.set()
            watcher.join()
            if interrupted:
                subprocess.run(["sudo", "-n", "iptables", "-D", *rule], check=True, timeout=10)

        if fault_errors:
            raise fault_errors[0]
        assert interrupted, f"Coupure jamais déclenchée pour {protocol}, envoi={upload}, {mode}, {fraction:.0%}"
        if transfer_error is None:
            raise AssertionError(f"Transfert terminé malgré la coupure à {interrupted[0]} octets")
        assert digest(source_path) == original, "La source a changé"
        if mode in ("copy", "move_new"):
            assert not target_path.exists(), "La copie partielle a été publiée"
        else:
            assert digest(target_path) == previous, "La destination a changé"
        if not upload:
            assert not set(local_dir.glob(".mirivue-transfer-*")), "Copie temporaire locale restante"
        print(f"{protocol} : envoi={upload}, {mode}, seuil={fraction:.0%}, coupure à {interrupted[0]} octets — intégrité vérifiée")

print(f"Début de la qualification {protocol}", flush=True)
for upload in (False, True):
    for mode in ("copy", "replace", "move", "move_new"):
        for fraction in (0.01, 0.50):
            verify(upload, mode, fraction)

with tempfile.TemporaryDirectory() as folder:
    local = Path(folder) / "qualification.bin"
    local.write_bytes(b"nouvelle destination")
    remote = remote_file(local.name)
    gio_backend.replace(backend.gio.File.new_for_path(str(local)), remote)
    assert (directory / local.name).read_bytes() == local.read_bytes()
    print(f"{protocol} : remplacement sortant abouti — intégrité vérifiée")


def measure_navigation():
    """Measure the installed window on the same local and GVfs directory."""
    context = backend.glib.MainContext.default()

    def wait(predicate):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if predicate():
                return
            if not context.iteration(False):
                time.sleep(.001)
        raise AssertionError('Délai de chargement dépassé')

    with tempfile.TemporaryDirectory(dir=directory) as data, tempfile.TemporaryDirectory() as state:
        folder = Path(data)
        for index in range(4096):
            (folder / f'file-{index:04}.txt').touch()
        target = remote_file(folder.name)
        window = backend.desktop_window(Path(state))
        try:
            pane = window.active
            locations = [('local', backend.gio.File.new_for_path(data)), (protocol, target)]
            for label, location in locations * 3:
                started = time.monotonic()
                pane.open_remote(location)
                batches = []
                pane.remote_model.connect('items-changed', lambda *_: batches.append(len(pane.items)))
                wait(lambda: not pane.remote_model.is_loading() and pane.sorted.get_n_items() == 4096)
                elapsed = time.monotonic() - started
                assert len(pane.items) == 4096
                assert {item.name for item in pane.items.values()} == {p.name for p in folder.iterdir()}
                print(f'INVENTAIRE {label} 4096 lignes {len(batches)} lots ancien_index={sum(batches)} index={len(pane.items)} {elapsed:.3f} s', flush=True)
            small = folder / 'subset'
            small.mkdir()
            for index in range(128):
                (small / f'{index}.txt').touch()
            pane.open_remote(target.get_child('subset'))
            wait(lambda: not pane.remote_model.is_loading() and pane.sorted.get_n_items() == 128)
            signals = []
            pane.selection.connect('selection-changed', lambda *_: signals.append(1))
            started = time.monotonic()
            window.lookup_action('invert-selection').activate(None)
            elapsed = time.monotonic() - started
            assert len(pane.selected()) == 128
            assert len(signals) == 1, "L’inversion doit être atomique"
            print(f'INVERSION {protocol} 128 lignes {len(signals)} notification {elapsed:.6f} s', flush=True)
        finally:
            window.shutdown()


measure_navigation()


def verify_g1_late_entry(upload, late):
    """Move a real folder between local and GVfs; add data after final verification."""
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as local_root, tempfile.TemporaryDirectory(dir=directory) as remote_root:
        local_parent = Path(local_root)
        remote_parent = Path(remote_root)
        source_parent, target_parent = (local_parent, remote_parent) if upload else (remote_parent, local_parent)
        source_path = source_parent / "source"
        target_path = target_parent / "source"
        source_path.mkdir()
        (source_path / "copied.txt").write_bytes(b"contenu initial")
        local = backend.gio.File.new_for_path(str(local_parent))
        remote = remote_file(remote_parent.name)
        source, destination = (local.get_child("source"), remote) if upload else (remote.get_child("source"), local)
        original = gio_backend._delete_moved_tree
        injected = False
        def inject(*args, **kwargs):
            nonlocal injected
            if late and not injected:
                injected = True
                (source_path / "late.txt").write_bytes(b"nouvelle donnees a conserver")
            return original(*args, **kwargs)
        with patch.object(gio_backend, "_delete_moved_tree", side_effect=inject):
            result = gio_backend.transfer([source], destination, move=True)
        assert (target_path / "copied.txt").read_bytes() == b"contenu initial"
        if late:
            assert injected, "La suppression apres copie n'a pas ete atteinte"
            assert (source_path / "late.txt").read_bytes() == b"nouvelle donnees a conserver"
            assert result[0][2], "Aucun avertissement de source modifiee"
        else:
            assert not source_path.exists(), "Le deplacement normal n'a pas termine"
            assert not result[0][2], result[0][2]
        print(f"G-1 {protocol} envoi={upload} ajout_tardif={late} : integrite verifiee", flush=True)

for upload in (False, True):
    for late in (False, True):
        verify_g1_late_entry(upload, late)

