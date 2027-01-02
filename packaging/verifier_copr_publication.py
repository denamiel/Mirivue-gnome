"""Verify stable COPR targets and the exact git archive contained in their SRPM."""
import gzip
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import time
import json
import urllib.request
from pathlib import PurePosixPath
_signed_spec = importlib.util.spec_from_file_location('mirivue_signed_copr', Path(__file__).with_name('signed_copr.py'))
_signed = importlib.util.module_from_spec(_signed_spec)
_signed_spec.loader.exec_module(_signed)
verify_result = _signed.verify_result
BASE = 'https://copr.fedorainfracloud.org/api_3/'
TARGETS = {'fedora-44-x86_64', 'fedora-45-x86_64'}


def api(path):
    with urllib.request.urlopen(BASE + path, timeout=40) as response:
        return json.load(response)


def archive_files(data):
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        files, seen = {}, set()
        for item in archive.getmembers():
            path = PurePosixPath(item.name)
            if path.is_absolute() or '..' in path.parts or path.as_posix() != item.name.rstrip('/') or not path.parts:
                raise ValueError('Unsafe source archive member')
            if item.name in seen:
                raise ValueError('Duplicate source archive member')
            seen.add(item.name)
            if item.isfile():
                files[item.name] = (item.mode, hashlib.sha256(archive.extractfile(item).read()).hexdigest())
            elif item.issym():
                files[item.name] = ('link', item.linkname)
            elif not item.isdir():
                raise ValueError('Unexpected source archive member type')
        return archive.pax_headers.get('comment'), files


def extract_source_archive(payload, name):
    # RPM 6 prefixes source payload paths with './'; older RPMs omit it.
    listing = subprocess.run(['cpio','--quiet','-it'],input=payload,capture_output=True,check=True).stdout.decode().splitlines()
    if sum(member in (name, './'+name) for member in listing) != 1:
        raise ValueError('Expected source member missing or duplicated')
    result = subprocess.run(['cpio', '--quiet', '-i', '--to-stdout', name, './' + name],
                            input=payload, capture_output=True, check=True).stdout
    if not result:
        raise ValueError('Expected source archive is missing from the RPM payload')
    return result


def verify_archive(actual, expected, sha):
    comment, files = archive_files(gzip.decompress(actual))
    if files != archive_files(expected)[1]:
        raise ValueError('COPR source archive does not match the tested commit')


def verify_local_source(path, version, sha):
    payload = subprocess.check_output(['rpm2cpio', str(path)])
    source_name = f'mirivue-gnome-{version}.tar.gz'
    actual = extract_source_archive(payload, source_name)
    auxiliary = ('mirivue-gnome.spec',)
    listing = subprocess.run(['cpio','--quiet','-it'],input=payload,capture_output=True,check=True).stdout.decode().splitlines()
    normalized = [member.removeprefix('./') for member in listing]
    if sorted(normalized) != sorted([source_name,*auxiliary]):
        raise ValueError('Unexpected SRPM payload members')
    for member in auxiliary:
        expected_file = subprocess.check_output(['git','show',f'{sha}:packaging/fedora/{member}'])
        if extract_source_archive(payload,member) != expected_file:
            raise ValueError('SRPM auxiliary file differs from tested commit: ' + member)
    # Recreate from the exact clean commit, not the current workspace.
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        tracked = subprocess.check_output(['git','archive','--format=tar',sha])
        checkout = base/'source'; checkout.mkdir()
        with tarfile.open(fileobj=io.BytesIO(tracked)) as archive:
            archive.extractall(checkout, filter='data')
        target = base/'expected'
        subprocess.run(['python3',str(checkout/'packaging/make_source.py'),'--output',str(target),'--no-aur'],cwd=checkout,check=True)
        expected = gzip.decompress((target/source_name).read_bytes())
    verify_archive(actual, expected, sha)


def main():
    spec = importlib.util.spec_from_file_location('rpm_guard', Path(__file__).parent / 'fedora/verifier-revision-publication.py')
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    _, version, release = guard.spec_evr(Path('packaging/fedora/mirivue-gnome.spec').read_text())
    expected = version + '-' + release
    sha = os.environ['GITHUB_SHA']
    if subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip() != sha:
        raise ValueError('Verifier checkout does not match tested commit')
    floor_spec = importlib.util.spec_from_file_location('stable_floor', Path(__file__).parent / 'fedora/stable_floor.py')
    floor = importlib.util.module_from_spec(floor_spec); floor_spec.loader.exec_module(floor)
    for _ in range(60):
        builds = api('build/list/?ownername=pdenams&projectname=applications&packagename=mirivue-gnome&limit=100')['items']
        matching = [b for b in builds if b.get('ownername')=='pdenams' and b.get('projectname')=='applications'
                    and (b.get('source_package') or {}).get('name')=='mirivue-gnome'
                    and (b.get('source_package') or {}).get('version')
                    and floor.version_label(b['source_package']['version']) == ('0',version,release)]
        if matching:
            build = max(matching, key=lambda b: b['id'])
            states = {b['name']: b['state'] for b in api(f"build-chroot/list/?build_id={build['id']}")['items']}
            print(build['id'], expected, states, flush=True)
            if any(states.get(name) in ('failed', 'canceled') for name in TARGETS):
                raise ValueError('COPR stable build failed')
            if all(states.get(name) == 'succeeded' for name in TARGETS):
                with tempfile.TemporaryDirectory() as folder:
                    verify_result(build,'mirivue-gnome',version,release,Path(folder),
                                  lambda path, ver: verify_local_source(path,ver,sha))
                print('Both stable targets, signed RPMs and exact source commit are verified.')
                return
        time.sleep(20)
    raise TimeoutError('COPR publication did not complete within twenty minutes')


if __name__ == '__main__':
    main()
