"""Verify the exact signed COPR output for a nominated build; never publish."""
import json
from pathlib import Path
import re
import subprocess
import urllib.parse
import urllib.request

API = 'https://copr.fedorainfracloud.org/api_3/'
BACKEND = 'https://download.copr.fedorainfracloud.org/results/pdenams/applications/'
FINGERPRINT = '881B705510BF8155B40911D1F1CEFF4A9A3A3796'
ARCHES = {'mirivue-kde': 'x86_64', 'mirivue-gnome': 'noarch'}
TARGETS = {'fedora-44-x86_64', 'fedora-45-x86_64'}


def api(path):
    with urllib.request.urlopen(API + path, timeout=40) as response:
        if not response.geturl().startswith(API):
            raise ValueError('Unexpected COPR API endpoint')
        return json.load(response)


class ExactRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, expected):
        self.expected = expected
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl != self.expected:
            raise ValueError('Unexpected COPR redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, target, maximum, redirect=None):
    if not url.startswith(BACKEND):
        raise ValueError('Unexpected COPR result URL')
    opener = urllib.request.build_opener(ExactRedirect(redirect))
    with opener.open(url, timeout=60) as response, target.open('wb') as stream:
        if response.geturl() not in (url,redirect):
            raise ValueError('Unexpected COPR redirect')
        size = 0
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            if size > maximum:
                raise ValueError('COPR download exceeded size limit')
            stream.write(chunk)
    if not size:
        raise ValueError('Empty COPR download')


def checked_output(args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def prepare_key(root):
    key = root / 'pubkey.gpg'
    download(BACKEND + 'pubkey.gpg', key, 64 * 1024)
    home = root / 'gnupg'
    home.mkdir(mode=0o700)
    lines = checked_output(['gpg','--batch','--homedir',str(home),'--show-keys','--with-colons',str(key)]).splitlines()
    pub = [line for line in lines if line.startswith('pub:')]
    fprs = [line.split(':')[9] for line in lines if line.startswith('fpr:')]
    if len(pub) != 1 or not fprs or fprs[0] != FINGERPRINT:
        raise ValueError('COPR signing key changed or unexpected key included')
    db = root / 'rpmdb'
    db.mkdir()
    subprocess.run(['rpm','--dbpath',str(db),'--initdb'],check=True)
    subprocess.run(['rpmkeys','--dbpath',str(db),'--import',str(key)],check=True)
    return db


def check_rpm(path, db, package, version, release, arch):
    signatures = checked_output(['rpmkeys','--dbpath',str(db),'--checksig','--verbose',str(path)])
    if not re.search(r'signature.*key fingerprint: '+ FINGERPRINT.lower() + r':\s*OK', signatures, re.I):
        raise ValueError('RPM signature absent or unexpected')
    # Only inspect header after a successful signature check and exact key.
    fields = checked_output(['rpm','--dbpath',str(db),'-qp','--qf','%{NAME}\t%{VERSION}\t%{RELEASE}\t%{ARCH}\t%{EPOCHNUM}\t%{SOURCERPM}\t%{SOURCEPACKAGE}',str(path)]).strip().split('\t')
    if len(fields) != 7 or fields[:3] != [package,version,release] or fields[4] != '0':
        raise ValueError(f'Unexpected signed RPM identity: {fields}')
    if arch == 'src':
        # RPM SRPM headers can carry the declared binary target arch, not
        # literal "src". Require the source-package flag and no SourceRPM.
        if fields[3] not in ('src',ARCHES[package]) or fields[5] != '(none)' or fields[6] != '1':
            raise ValueError(f'Not the expected signed source RPM: {fields}')
    elif fields[3] != arch or fields[5] != f'{package}-{version}-{release}.src.rpm' or fields[6] not in ('0','(none)'):
        raise ValueError(f'Not the expected signed binary RPM: {fields}')
    print('COPR_SIGNED_RPM_OK',path.name,FINGERPRINT,flush=True)


def repo_rows(result, package, version, release, repoid):
    """Select the exact NEVRA and prove both arches originate in our sole repo."""
    expected = {(package, f'{version}-{release}', arch, repoid)
                for arch in ('src', ARCHES[package])}
    found = []
    for line in result.splitlines():
        if '|' not in line:
            continue
        fields = line.strip().split('|')
        if len(fields) != 4:
            raise ValueError('Unexpected DNF repository record format')
        name, evr, arch, repo = fields
        if name == package and evr.removeprefix('0:') == f'{version}-{release}':
            found.append((name,evr.removeprefix('0:'),arch,repo))
    if len(found) != len(expected) or set(found) != expected:
        raise ValueError(f'Exact RPMs not uniquely available from the common repository: {found}')


def download_published(root, target, package, version, release):
    # COPR's old result URL now redirects through Pulp and its CDN. Use the
    # supported DNF5 repository metadata route, previously qualified on Fedora
    # 44/45, not a guessed redirect chain. No persistent repository changes,
    # package installation, authentication or other repositories are involved.
    if target not in TARGETS or package not in ARCHES:
        raise ValueError('Unexpected target or package')
    repo = 'mirivue-copr-common-' + target
    folder = root / target
    folder.mkdir()
    cache = folder / 'cache'
    cache.mkdir()
    args = ['dnf5', '--releasever='+target.split('-')[1], '--forcearch=x86_64',
            '--repofrompath='+repo+','+BACKEND+target+'/', '--repo='+repo,
            '--setopt=cachedir='+str(cache), '--setopt=system_cachedir='+str(cache),
            '--setopt='+repo+'.gpgcheck=1', '--setopt='+repo+'.sslverify=1',
            '--setopt='+repo+'.skip_if_unavailable=0',
            '--setopt='+repo+'.gpgkey='+ (root/'pubkey.gpg').resolve().as_uri()]
    # DNF verifies payload checksums against repository metadata. The
    # independently pinned RPM signature and header are checked afterwards.
    result = checked_output(args+['--refresh','repoquery','--available',
                 '--queryformat','%{name}|%{evr}|%{arch}|%{repoid}\\n', package])
    repo_rows(result,package,version,release,repo)
    specs = [f'{package}-{version}-{release}.{arch}' for arch in sorted({'src',ARCHES[package]})]
    subprocess.run(args + ['download','--destdir='+str(folder),*specs],check=True,timeout=180)
    expected = {spec+'.rpm' for spec in specs}
    downloaded = {f.name for f in folder.glob('*.rpm')}
    if downloaded != expected:
        raise ValueError('DNF did not download exactly the requested RPMs')
    for filename in sorted(expected):
        path = folder / filename
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 128*1024*1024:
            raise ValueError('Unexpected downloaded RPM file')
    print('COPR_DNF_EXACT_REPOSITORY_OK',target,repo,flush=True)
    return folder


def verify_result(build, package, version, release, root, source_checker=None):
    if (package not in ARCHES or build.get('ownername') != 'pdenams' or
        build.get('projectname') != 'applications' or
        (build.get('source_package') or {}).get('name') != package or
        (build.get('source_package') or {}).get('version') != f'{version}-{release}' or
        type(build.get('id')) is not int or build['id'] <= 0):
        raise ValueError('Wrong COPR build owner/project/package/version')
    ident = build['id']
    # DNF repository metadata is NEVRA-specific, not build-id-specific. Require exactly one
    # matching build (including queued or failed duplicate NEVRAs) before
    # trusting that published path; recheck after all downloads.
    def unique_build():
        matches = []
        seen = set()
        for offset in range(0,10000,100):
            query = urllib.parse.urlencode({'ownername':'pdenams','projectname':'applications',
                                           'packagename':package,'limit':100,'offset':offset})
            page = api('build/list/?' + query)['items']
            for row in page:
                rid = row['id']
                if rid in seen:
                    raise ValueError('COPR history changed during pagination')
                seen.add(rid)
                if (row.get('source_package') or {}).get('version') == f'{version}-{release}':
                    matches.append(rid)
            if len(page) < 100:
                break
        else:
            raise ValueError('COPR history exceeds verification limit')
        if matches != [ident]:
            raise ValueError('COPR NEVRA does not identify a unique build')
    unique_build()
    root.mkdir(exist_ok=True, parents=True)
    db = prepare_key(root)
    items = api(f'build-chroot/list/?build_id={ident}')['items']
    if len(items) != len(TARGETS) or {i['name'] for i in items} != TARGETS:
        raise ValueError('Unexpected COPR build targets')
    for chroot in sorted(items,key=lambda i:i['name']):
        target = chroot['name']
        if chroot['state'] != 'succeeded':
            raise ValueError('COPR target not successfully built')
        # The exact result directory is separately determined from the API.
        if chroot.get('result_url') != BACKEND + f'{target}/{ident:08d}-{package}/':
            raise ValueError('COPR result directory does not match the nominated build')
        dist = '.fc' + target.split('-')[1]
        r = release + dist
        query = urllib.parse.urlencode({'build_id':ident,'chrootname':target})
        packages = api('build-chroot/built-packages?' + query)['packages']
        expected_arch = {'src', ARCHES[package]}
        if (len(packages) != len(expected_arch) or {p['arch'] for p in packages} != expected_arch or
            any(p.get('name') != package or p.get('version') != version or p.get('release') != r
                or p.get('epoch') not in (None,0,'0') for p in packages)):
            raise ValueError('Unexpected built packages for '+target)
        folder = download_published(root,target,package,version,r)
        for arch in sorted(expected_arch):
            filename = f'{package}-{version}-{r}.{arch}.rpm'
            path = folder / filename
            check_rpm(path,db,package,version,r,arch)
            if arch == 'src' and source_checker is not None:
                source_checker(path,version)
        print('COPR_EXACT_BUILD_TARGET_OK',ident,target,flush=True)
    unique_build()
