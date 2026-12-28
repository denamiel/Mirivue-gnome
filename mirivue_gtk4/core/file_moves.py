'Explicit, no-overwrite moves. Cross-volume copies are staged before publication.'

from ..i18n import tr

from collections import Counter
import hashlib
import errno
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
from .platform_services import services

TECHNICAL = {
    'hdr',
    'sdr',
    'uhd',
    'hd',
    'fhd',
    'hevc',
    'avc',
    'aac',
    'ac',
    'dts',
    'truehd',
    'atmos',
    'bluray',
    'bdrip',
    'brrip',
    'webrip',
    'web',
    'dl',
    'dvdrip',
    'remux',
    'multi',
    'vostfr',
    'vf',
    'vff',
    'vfq',
    'french',
    'eng',
    'mkv',
    'mp4',
    'avi',
    'saison',
    'season',
    'episode',
    'ep',
}


def suggest_folder(paths):
    sequences = []
    for path in paths:
        tokens = re.findall('[^\\W_]+', Path(path).stem, flags=re.UNICODE)
        sequences.append(
            [
                t
                for t in tokens
                if len(t) > 1
                and (not any((c.isdigit() for c in t)))
                and (t.casefold() not in TECHNICAL)
                and (not (t.isupper() and re.fullmatch('[IVXLCDM]+', t)))
            ]
        )
    counts = Counter((word for tokens in sequences for word in {t.casefold() for t in tokens}))
    repeated = {t for t, count in counts.items() if count >= 2}
    if not repeated:
        return tr('Dossier sans titre')
    best = max((counts[t] for t in repeated))
    chosen = {t for t in repeated if counts[t] >= max(2, best - 1)}
    ordered = []
    for tokens in sequences:
        for token in tokens:
            if token.casefold() in chosen and token.casefold() not in {t.casefold() for t in ordered}:
                ordered.append(token)
    return ' '.join(ordered[:6])[:100].strip() or tr('Dossier sans titre')


def available_name(folder, base):
    """Return base, or "base 2", "base 3"… : the first name free in folder."""
    folder = Path(folder)
    if not exists(folder / base):
        return base
    number = 2
    while exists(folder / f'{base} {number}'):
        number += 1
    return f'{base} {number}'


def untitled_folder_name(folder):
    """Default name of a new folder, as in GNOME Files: "Dossier sans titre"."""
    return available_name(folder, tr('Dossier sans titre'))


def valid_name(name):
    return services.validate_portable_name(name) is None


def invalid_name_reason(name):
    return services.validate_portable_name(name) or tr('Nom invalide.')


def exists(path):
    return os.path.lexists(path)


def normalize_sources(paths):
    paths = list(dict.fromkeys((Path(p).absolute() for p in paths)))
    selected = set(paths)
    return [
        p
        for p in paths
        if not any((parent in selected and (not parent.is_symlink()) for parent in p.parents))
    ]


def validate_target(source, target):
    source = Path(source)
    target = Path(target)
    if not exists(source):
        raise OSError(tr('La source n’existe plus.'))
    if not target.parent.is_dir():
        raise OSError(tr('Le dossier de destination est inaccessible.'))
    if source.is_dir() and (not source.is_symlink()):
        resolved = source.resolve()
        parent = target.parent.resolve()
        if parent == resolved or resolved in parent.parents:
            raise OSError(tr('Impossible de déplacer un dossier à l’intérieur de lui-même.'))
    if exists(target):
        raise FileExistsError(tr('Un élément porte déjà ce nom dans la destination.'))


def rename_noreplace(source, target):
    'Atomically rename without replacing a destination on the current OS.'
    services.rename_no_replace(Path(source), Path(target))


def _fsync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _entry_signature(st, link=''):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns,
            link)


def _delete_verified_tree(source, before, cancelled):
    """Unlink only inventory entries; do not discover new children at removal.

    Directory descriptors anchor traversal and reject symlink replacement.
    An empty-directory removal fails safely if an unlisted child appears.
    """
    children = {}
    for relative in before:
        if relative != '.':
            path = Path(relative)
            children.setdefault(str(path.parent), []).append(path.name)

    def verify(fd, name, expected):
        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
        link = os.readlink(name, dir_fd=fd) if stat.S_ISLNK(st.st_mode) else ''
        if _entry_signature(st, link) != expected:
            raise OSError(tr('La source a changé pendant la copie. Elle a été conservée ; recommencez.'))
        return st

    def visit(fd, name, relative):
        if cancelled():
            raise InterruptedError()
        expected = before[relative]
        st = verify(fd, name, expected)
        if not stat.S_ISDIR(st.st_mode):
            os.unlink(name, dir_fd=fd)
            return
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        child_fd = os.open(name, flags, dir_fd=fd)
        try:
            if _entry_signature(os.fstat(child_fd)) != expected:
                raise OSError(tr('La source a changé pendant la copie. Elle a été conservée ; recommencez.'))
            for child in children.get(relative, ()):
                visit(child_fd, child, str(Path(relative) / child))
            if cancelled():
                raise InterruptedError()
            # Removing the known children changes directory times. Only
            # identity can be compared now; rmdir is non-recursive and
            # refuses a directory that contains a newly created entry.
            current = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if (current.st_dev, current.st_ino, current.st_mode) != expected[:3]:
                raise OSError(tr('La source a changé pendant la copie. Elle a été conservée ; recommencez.'))
            os.rmdir(name, dir_fd=fd)
        finally:
            os.close(child_fd)

    parent_fd = os.open(source.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        visit(parent_fd, source.name, '.')
    finally:
        os.close(parent_fd)


def tree_snapshot(path, cancelled=lambda: False):
    output = {}

    def visit(p):
        if cancelled():
            raise InterruptedError()
        st = p.lstat()
        if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode)):
            raise OSError(tr('Ce dossier contient un élément spécial qui ne peut pas être déplacé.'))
        output[str(p.relative_to(path))] = _entry_signature(
            st, os.readlink(p) if stat.S_ISLNK(st.st_mode) else ''
        )
        if stat.S_ISDIR(st.st_mode):
            for child in p.iterdir():
                visit(child)

    visit(path)
    return output


def _move_one(
    source,
    target,
    cancelled=lambda: False,
    progress=lambda text: None,
    copy_only=False,
    bytes_progress=lambda done, total: None,
):
    source = Path(source)
    target = Path(target)
    validate_target(source, target)
    if cancelled():
        raise InterruptedError()
    if not copy_only:
        try:
            rename_noreplace(source, target)
            return ''
        except OSError as error:
            if error.errno != errno.EXDEV:
                raise
    before = tree_snapshot(source, cancelled)
    total_bytes = 2 * sum((info[3] for info in before.values() if stat.S_ISREG(info[2])))
    transferred = 0
    bytes_progress(0, total_bytes)
    staging = Path(tempfile.mkdtemp(prefix='.mirivue-deplacement-', dir=target.parent))
    staged = staging / source.name

    def copy_file(src, dst):
        nonlocal transferred
        if cancelled():
            raise InterruptedError()
        progress(tr('Copie de ') + Path(src).name)
        digest = hashlib.sha256()
        with open(src, 'rb') as incoming, open(dst, 'xb') as outgoing:
            while True:
                if cancelled():
                    raise InterruptedError()
                data = incoming.read(1024 * 1024)
                if not data:
                    break
                outgoing.write(data)
                digest.update(data)
                transferred += len(data)
                bytes_progress(transferred, total_bytes)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        progress(tr('Vérification de ') + Path(src).name)
        copied = hashlib.sha256()
        with open(dst, 'rb') as stream:
            while True:
                if cancelled():
                    raise InterruptedError()
                data = stream.read(1024 * 1024)
                if not data:
                    break
                copied.update(data)
                transferred += len(data)
                bytes_progress(transferred, total_bytes)
        if copied.digest() != digest.digest():
            raise OSError(tr('La copie ne correspond pas au contenu lu. La source est conservée.'))
        shutil.copystat(src, dst)
        return dst

    try:
        if source.is_symlink():
            os.symlink(os.readlink(source), staged)
        elif source.is_dir():
            shutil.copytree(source, staged, symlinks=True, copy_function=copy_file)
        else:
            copy_file(source, staged)
        if tree_snapshot(source, cancelled) != before:
            raise OSError(tr('La source a changé pendant la copie. Elle a été conservée ; recommencez.'))
        if cancelled():
            raise InterruptedError()
        rename_noreplace(staged, target)
        if copy_only:
            return ''
        try:
            # The destination name must be durable before removing an
            # original on a different volume. If this filesystem cannot
            # confirm the directory flush, keep the source instead.
            _fsync_directory(target.parent)
            _delete_verified_tree(source, before, cancelled)
        except OSError:
            return tr(
                'La copie est disponible à destination, mais la source n’a pas pu être entièrement supprimée. Vérifiez les deux emplacements.'
            )
        return ''
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def move_one(
    source,
    target,
    cancelled=lambda: False,
    progress=lambda text: None,
    copy_only=False,
    bytes_progress=lambda done, total: None,
):
    from .media import companion, AUDIO_EXT, IMAGE_EXT
    from .metadata import EXTENSIONS
    from .extensions import fingerprint

    side = companion(source)
    target_side = companion(target)
    has_side = (
        source.suffix.lower() in EXTENSIONS | AUDIO_EXT | IMAGE_EXT and source.is_file() and side.is_file()
    )
    created = False
    signature = None
    published = None
    if has_side:
        if side.is_symlink() or exists(target_side):
            raise OSError(errno.EEXIST, tr('Conflit de fichier compagnon XMP'), str(target_side))
        signature = fingerprint(side)
        _move_one(side, target_side, cancelled, progress, copy_only=True)
        published = fingerprint(target_side)
        created = True
    try:
        warning = _move_one(source, target, cancelled, progress, copy_only, bytes_progress)
    except BaseException:
        if created and fingerprint(target_side) == published:
            target_side.unlink()
        raise
    if has_side and (not copy_only):
        if warning:
            # A partial or non-durable main move must not remove its
            # companion source independently.
            return warning + tr(' Le compagnon XMP source a été conservé.')
        try:
            if fingerprint(side) == signature:
                side.unlink()
            else:
                warning = (warning or '') + tr(' Le compagnon XMP source a changé et a été conservé.')
        except OSError:
            warning = (warning or '') + tr(' Le compagnon XMP source n’a pas pu être retiré.')
    return warning

def replace_one(source, target, cancelled=lambda: False, progress=lambda text: None,
                copy_only=False, bytes_progress=lambda done, total: None):
    """Replace atomically on one volume, otherwise stage a verified copy.

    Cross-volume source deletion is a separate, post-publication step. A
    process killed before commit leaves the original names untouched.
    """
    from .file_safety import check_removal
    from .media import companion, AUDIO_EXT, IMAGE_EXT
    from .metadata import EXTENSIONS

    source, target = Path(source).absolute(), Path(target).absolute()
    if source == target or (target.parent.resolve() / target.name == source.parent.resolve() / source.name):
        raise ValueError(tr('La source et la destination sont identiques.'))
    if source.is_dir() or target.is_dir():
        raise IsADirectoryError(str(target))
    check_removal(target)
    if not copy_only:
        check_removal(source)
    original_source = tree_snapshot(source, cancelled)
    original_target = tree_snapshot(target, cancelled)
    source_side, target_side = companion(source), companion(target)
    has_side = source.suffix.lower() in EXTENSIONS | AUDIO_EXT | IMAGE_EXT and source.is_file() and source_side.is_file()
    if has_side and (source_side.is_symlink() or exists(target_side)):
        raise FileExistsError(tr('Conflit de fichier compagnon XMP'))
    original_side = tree_snapshot(source_side, cancelled) if has_side else None
    # POSIX rename replaces the target atomically without allocating a
    # second copy. Try the syscall, not a filesystem-type heuristic: only
    # EXDEV authorizes the copy/delete path. Keep multi-file XMP operations
    # staged, since two directory entries cannot be atomically co-published.
    if not copy_only and not has_side:
        if original_source['.'][:2] == original_target['.'][:2]:
            raise ValueError(tr('La source et la destination sont identiques.'))
        if (tree_snapshot(source, cancelled) != original_source or
                tree_snapshot(target, cancelled) != original_target):
            raise OSError(tr('La source ou la destination a changé ; opération interrompue.'))
        if cancelled():
            raise InterruptedError()
        try:
            os.replace(source, target)
        except OSError as error:
            if error.errno != errno.EXDEV:
                raise
        else:
            try:
                _fsync_directory(target.parent)
                if source.parent != target.parent:
                    _fsync_directory(source.parent)
            except OSError:
                return tr('Le remplacement a été réalisé, mais la synchronisation du système de fichiers n’a pas pu être confirmée.')
            if exists(source):
                return tr('Le remplacement a été réalisé, mais un élément existe de nouveau à la source. Il a été conservé.')
            return ''
    staging = Path(tempfile.mkdtemp(prefix='.mirivue-remplacement-', dir=target.parent))
    staged = staging / target.name
    side_published = None
    committed = False
    try:
        move_one(source, staged, cancelled, progress, copy_only=True, bytes_progress=bytes_progress)
        if cancelled():
            raise InterruptedError()
        if tree_snapshot(source, cancelled) != original_source or (has_side and tree_snapshot(source_side, cancelled) != original_side):
            raise OSError(tr('La source a changé pendant la copie ; elle est conservée.'))
        if tree_snapshot(target, cancelled) != original_target:
            raise OSError(tr('La destination a changé pendant la copie.'))
        if has_side:
            rename_noreplace(companion(staged), target_side)
            side_published = tree_snapshot(target_side)
        if cancelled():
            raise InterruptedError()
        if tree_snapshot(target, cancelled) != original_target:
            raise OSError(tr('La destination a changé pendant la copie.'))
        # Same-volume atomic rename: the target is old or new, never absent.
        os.replace(staged, target)
        committed = True
        if copy_only:
            return ''
        try:
            # Do not delete the source before the destination directory entry
            # is durable. A filesystem unable to flush it keeps the source.
            _fsync_directory(target.parent)
            _delete_verified_tree(source, original_source, cancelled)
            if has_side:
                _delete_verified_tree(source_side, original_side, cancelled)
        except OSError:
            return tr('La copie est disponible à destination, mais la source n’a pas pu être entièrement supprimée. Vérifiez les deux emplacements.')
        return ''
    finally:
        if not committed and side_published is not None:
            try:
                if tree_snapshot(target_side) == side_published:
                    target_side.unlink()
            except OSError:
                pass
        shutil.rmtree(staging, ignore_errors=True)

