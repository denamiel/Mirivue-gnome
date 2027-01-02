"""Read-only qualification: actual published signed RPMs, and local SRPM source identity."""
import gzip
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import urllib.request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'packaging'))
from verifier_copr_publication import archive_files, verify_archive, verify_local_source
from signed_copr import api, verify_result, ExactRedirect, repo_rows, ARCHES

PACKAGE='mirivue-gnome'
BASELINE_ID=11647696
BASELINE_VERSION='1.0.8'
BASELINE_RELEASE='3'


class SourceArchives(unittest.TestCase):
    def make_archive(self, content=b'test', mode=0o644, names=('fixture/file',), comment='abc'):
        out=io.BytesIO()
        with tarfile.open(fileobj=out,mode='w',format=tarfile.PAX_FORMAT,pax_headers={'comment':comment}) as archive:
            for name in names:
                item=tarfile.TarInfo(name)
                item.mode=mode;item.size=len(content)
                archive.addfile(item,io.BytesIO(content))
        return out.getvalue()

    def test_exact_and_reject_modified(self):
        actual=self.make_archive()
        verify_archive(gzip.compress(actual),actual,'abc')
        for different in (self.make_archive(content=b'changed'),self.make_archive(mode=0o755),
                         self.make_archive(names=('fixture/other',))):
            with self.assertRaises(ValueError):
                verify_archive(gzip.compress(different),actual,'abc')
        with self.assertRaises(ValueError):
            archive_files(self.make_archive(names=('fixture/file','fixture/file')))
        with self.assertRaises(ValueError):
            archive_files(self.make_archive(names=('../escape',)))
        # GNOME compares deterministic file payload, not a git pax comment.

    def test_refuse_unrelated_redirect_and_duplicate_build(self):
        handler=ExactRedirect('https://packages.redhat.com/expected')
        request=urllib.request.Request('https://download.copr.fedorainfracloud.org/results/fixture')
        for wrong in ('https://example.invalid/expected','https://packages.redhat.com/other'):
            with self.assertRaises(ValueError):
                handler.redirect_request(request,None,301,'',{},wrong)
        version=f'{BASELINE_VERSION}-{BASELINE_RELEASE}'
        build={'id':BASELINE_ID,'ownername':'pdenams','projectname':'applications',
               'source_package':{'name':PACKAGE,'version':version}}
        duplicate=dict(build,id=BASELINE_ID+1)
        with tempfile.TemporaryDirectory() as folder, patch('signed_copr.api',return_value={'items':[build,duplicate]}):
            with self.assertRaises(ValueError):
                verify_result(build,PACKAGE,BASELINE_VERSION,BASELINE_RELEASE,Path(folder))

    def test_require_exact_sources_and_binary_in_one_repository(self):
        repo='qualification'
        ref=BASELINE_RELEASE + '.fc44'
        binary=f'{PACKAGE}|{BASELINE_VERSION}-{ref}|{ARCHES[PACKAGE]}|{repo}'
        source=f'{PACKAGE}|0:{BASELINE_VERSION}-{ref}|src|{repo}'
        repo_rows(binary+'\n'+source,PACKAGE,BASELINE_VERSION,ref,repo)
        for invalid in (binary, binary+'\n'+source.replace(repo,'foreign'),
                        binary+'\n'+source+'\n'+source,
                        binary+'\n'+source.replace('|src|','|x86_64|')):
            with self.assertRaises(ValueError):
                repo_rows(invalid,PACKAGE,BASELINE_VERSION,ref,repo)
    
    def test_real_unsigned_srpm_matches_exact_git_commit(self):
        srpm=Path(sys.argv[1])
        self.assertTrue(srpm.is_file())
        sha=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
        version=subprocess.check_output(['rpm','-qp','--qf','%{VERSION}',str(srpm)],text=True).strip()
        verify_local_source(srpm,version,sha)
        print('COPR_LOCAL_SRPM_SOURCE_IDENTITY_OK',sha,flush=True)

    def test_real_published_signed_binary_and_srpm(self):
        build=api(f'build/{BASELINE_ID}')
        for field in ('ownername','projectname'):
            corrupted=dict(build);corrupted[field]='not-the-project'
            with tempfile.TemporaryDirectory() as folder:
                with self.assertRaises(ValueError):
                    verify_result(corrupted,PACKAGE,BASELINE_VERSION,BASELINE_RELEASE,Path(folder))
        with tempfile.TemporaryDirectory() as folder:
            verify_result(build,PACKAGE,BASELINE_VERSION,BASELINE_RELEASE,Path(folder))
        print('COPR_SIGNED_BASELINE_OK',PACKAGE,BASELINE_ID,flush=True)


if __name__=='__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Expected one local SRPM fixture path')
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(SourceArchives)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
