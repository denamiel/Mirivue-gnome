"""Plan publication only for a strictly newer, qualified stable Fedora RPM."""
import importlib.util
import os
from pathlib import Path
import subprocess

def main():
    publish = False
    if (os.environ.get('GITHUB_EVENT_NAME') in ('push','workflow_dispatch')
            and os.environ.get('GITHUB_REF') == 'refs/heads/main'
            and os.environ.get('COPR_COMMON_ENABLED') == 'true'):
        from check_release import version
        import re
        current = version()
        if re.fullmatch(r'\d+\.\d+\.\d+',current):
            subprocess.run(['python3','packaging/check_release.py','--require-license'],check=True)
            spec = importlib.util.spec_from_file_location('stable_floor', Path(__file__).parent / 'fedora/stable_floor.py')
            gate = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate)
            candidate = gate.rpm.spec_evr(Path('packaging/fedora/mirivue-gnome.spec').read_text())
            if candidate[1] != current: raise ValueError('RPM version differs from application')
            subprocess.run(['git','fetch','origin','publication-commun'],check=True)
            previous = gate.rpm.spec_evr(subprocess.check_output(['git','show','FETCH_HEAD:packaging/fedora/mirivue-gnome.spec'],text=True))
            publish,floor=gate.plan('mirivue-gnome',candidate,previous)
            print('Shared COPR floor: '+floor)
    print('New RPM revision: '+str(publish).lower())
    with open(os.environ['GITHUB_OUTPUT'],'a') as output:
        output.write('publish='+str(publish).lower()+'\n')
if __name__=='__main__':main()
