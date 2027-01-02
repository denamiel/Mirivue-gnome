#!/usr/bin/env python3
"""Read-only prepare verified metadata for an explicit COPR SRPM upload."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from verifier_copr_publication import verify_local_source

def prepare(out, commit, run_id):
    sha = subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    if not re.fullmatch(r'[0-9a-f]{40}',commit) or sha != commit:
        raise ValueError('Not the exact qualified checkout')
    if not re.fullmatch(r'[1-9][0-9]*',run_id):
        raise ValueError('Invalid workflow run')
    files = list(out.glob('*.src.rpm'))
    if len(files) != 1 or any(p.is_symlink() for p in files):
        raise ValueError('Expected one ordinary SRPM')
    srpm = files[0]
    name, version, release = subprocess.check_output(
        ['rpm','-qp','--qf','%{NAME}\n%{VERSION}\n%{RELEASE}',str(srpm)],text=True).splitlines()
    if name != 'mirivue-gnome' or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',version) or not re.fullmatch(r'[1-9][0-9]*(?:\.[0-9]+)*\.fc4[45]',release):
        raise ValueError('Not a stable SRPM for the expected package')
    if srpm.name != f'{name}-{version}-{release}.src.rpm':
        raise ValueError('Unexpected SRPM filename')
    verify_local_source(srpm, version, commit)
    digest = hashlib.sha256(srpm.read_bytes()).hexdigest()
    data = {'owner':'pdenams','project':'applications','package':name,'version':version,
            'release':release,'commit':commit,'workflow_run':int(run_id),
            'srpm':srpm.name,'sha256':digest,'source_verified':True,
            'targets':['fedora-44-x86_64','fedora-45-x86_64']}
    (out/'SHA256SUMS').write_text(f'{digest}  {srpm.name}\n')
    (out/'publication.json').write_text(json.dumps(data,indent=2)+'\n')
    print('COPR_SRPMS_READY_FOR_EXPLICIT_SUBMISSION',commit,digest)
    return data

if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('--commit',required=True)
    parser.add_argument('--run-id',required=True)
    args = parser.parse_args()
    prepare(args.out,args.commit,args.run_id)
