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
    subprocess.run(['rpmkeys','--dbpath',str(db),'--import',str(key)],check=True)
    return db


def check_rpm(path, db, package, version, release, arch):
    signatures = checked_output(['rpmkeys','--dbpath',str(db),'--checksig','--verbose',str(path)])
    if not re.search(r'signature.*key fingerprint: '+ FINGERPRINT.lower() + r':\s*OK', signatures, re.I):
        raise ValueError('RPM signature absent or unexpected')
    # Only inspect header after a successful signature check and exact key.
    fields = checked_output(['rpm','-qp','--qf','%{NAME}\t%{VERSION}\t%{RELEASE}\t%{ARCH}\t%{EPOCHNUM}\t%{SOURCERPM}\t%{SOURCEPACKAGE}',str(path)]).strip().split('\t')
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


def verify_result(build, package, version, release, root, source_checker=None):
    if (package not in ARCHES or build.get('ownername') != 'pdenams' or
        build.get('projectname') != 'applications' or
        (build.get('source_package') or {}).get('name') != package or
        (build.get('source_package') or {}).get('version') != f'{version}-{release}' or
        type(build.get('id')) is not int or build['id'] <= 0):
        raise ValueError('Wrong COPR build owner/project/package/version')
    ident = build['id']
    # COPR redirects build result RPMs to its Red Hat Pulp repository,
    # whose path is NEVRA-specific, not build-id-specific. Require exactly one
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
        for arch in sorted(expected_arch):
            filename = f'{package}-{version}-{r}.{arch}.rpm'
            path = root / filename
            pulp = f'https://packages.redhat.com/api/pulp-content/public-copr/pdenams/applications/{target}/Packages/{package[0]}/{filename}'
            download(chroot['result_url'] + filename,path,128*1024*1024,redirect=pulp)
            check_rpm(path,db,package,version,r,arch)
            if arch == 'src' and source_checker is not None:
                source_checker(path,version)
        print('COPR_EXACT_BUILD_TARGET_OK',ident,target,flush=True)
    unique_build()
