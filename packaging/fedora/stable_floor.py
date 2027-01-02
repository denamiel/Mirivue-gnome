#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only publication gate for the shared stable COPR.

The floor is the maximum of the verified migration baseline and every
identifiable build for this exact package in the shared project. A publication
branch is an additional floor, never the sole source of truth. This module
never submits a build or modifies a repository.
"""
import argparse
from functools import cmp_to_key
import importlib.util
import json
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.request

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('rpm_guard', HERE / 'verifier-revision-publication.py')
rpm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rpm)

OWNER = 'pdenams'
PROJECT = 'applications'
TARGETS = {'fedora-44-x86_64', 'fedora-45-x86_64'}
BASELINE = {'mirivue-kde': ('0', '1.3.0', '4'),
            'mirivue-gnome': ('0', '1.0.8', '3')}
TERMINAL = {'succeeded', 'failed', 'canceled', 'cancelled', 'skipped'}
ACTIVE = {'pending', 'starting', 'running', 'importing', 'forked',
          'waiting', 'queued', 'unknown'}

def version_label(value):
    """Parse COPR's source_package.version; optional dist suffix or epoch."""
    match = re.fullmatch(r'(?:(\d+):)?([0-9][A-Za-z0-9.+~^]*)-([0-9][A-Za-z0-9.+~^]*)', value)
    if not match:
        raise ValueError('Unrecognized COPR source EVR')
    epoch, version, release = match.groups()
    release = re.sub(r'\.fc\d+$', '', release)
    return epoch or '0', version, release

def stable(value):
    return value[0] == '0' and bool(re.fullmatch(r'\d+\.\d+\.\d+',value[1])) and bool(re.fullmatch(r'[1-9]\d*(?:\.\d+)*',value[2]))

def api(path, **params):
    url = 'https://copr.fedorainfracloud.org/api_3/' + path + '?' + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url,timeout=40) as response:
        payload = response.read(4 * 1024 * 1024 + 1)
    if len(payload) > 4 * 1024 * 1024:
        raise ValueError('COPR response exceeds bound')
    return json.loads(payload)

def common_floor(package, query=api):
    if package not in BASELINE:
        raise ValueError('Package is not part of this migration')
    value = query('build/list/',ownername=OWNER,projectname=PROJECT,packagename=package)
    items = value.get('items')
    if not isinstance(items,list) or not items:
        raise ValueError('No verified shared COPR history; refusing publication')
    meta=value.get('meta',{}) or {}
    if meta.get('offset',0) or (meta.get('limit') is not None and len(items)>=int(meta['limit'])):
        raise ValueError('Incomplete build listing')
    floors = [BASELINE[package]]
    seen = set()
    for b in items:
        if b.get('ownername')!=OWNER or b.get('projectname')!=PROJECT:
            raise ValueError('Unexpected build destination')
        ident = b.get('id')
        if not isinstance(ident,int) or ident in seen:
            raise ValueError('Missing or duplicated build id')
        seen.add(ident)
        source = b.get('source_package') or {}
        state = b.get('state')
        if state not in TERMINAL:
            # Unknown or active state is conservative hold, including a build
            # that has not resolved its SRPM identity yet. No duplicate upload.
            raise ValueError('Shared COPR package has unfinished build')
        if source.get('name')!=package:
            raise ValueError('Unexpected source package')
        if not source.get('version'):
            if state in {'failed','canceled','cancelled','skipped'}:
                continue
            raise ValueError('Succeeded build without source EVR')
        evr = version_label(source['version'])
        if not stable(evr):
            raise ValueError('Shared stable repository has non-stable source EVR')
        # Even a failed or partial build reserves its EVR. Reusing the same
        # release would ambiguously overlap the RPM chosen by DNF.
        floors.append(evr)
    if len(floors)<2:
        raise ValueError('No versioned shared COPR build')
    return max(floors,key=cmp_to_key(rpm.compare_evr))

def plan(package, candidate, published=None, query=api):
    if not stable(candidate):
        return False, 'nonstable'
    live = common_floor(package,query)
    floor = live
    if published is not None and rpm.compare_evr(published,floor)>0:
        floor=published
    return rpm.compare_evr(candidate,floor)>0, '-'.join(floor[1:])

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',choices=tuple(BASELINE))
    parser.add_argument('spec',type=Path)
    parser.add_argument('--published-spec',type=Path)
    parser.add_argument('--require-new',action='store_true')
    args=parser.parse_args()
    candidate=rpm.spec_evr(args.spec.read_text())
    published=rpm.spec_evr(args.published_spec.read_text()) if args.published_spec else None
    publish,floor=plan(args.package,candidate,published)
    print(json.dumps({'package':args.package,'candidate':candidate,'floor':floor,'publish':publish}))
    if args.require_new and not publish:
        sys.exit(1)
if __name__=='__main__':
    main()
