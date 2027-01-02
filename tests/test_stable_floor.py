import unittest
from unittest.mock import Mock
import importlib.util
from pathlib import Path
s=importlib.util.spec_from_file_location('stable_floor', Path(__file__).resolve().parents[1]/'packaging/fedora/stable_floor.py')
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
BASELINE, common_floor, plan, version_label = m.BASELINE,m.common_floor,m.plan,m.version_label

def b(package, version, ident=1,state='succeeded',project='applications',owner='pdenams'):
    return {'id':ident,'ownername':owner,'projectname':project,'state':state,
            'source_package':{'name':package,'version':version}}
def query(*builds, meta=None):
    return Mock(return_value={'items':list(builds),'meta':meta or {}})
class Tests(unittest.TestCase):
    def test_strict_order_migrated(self):
        for p,(e,v,r) in BASELINE.items():
            provider=query(b(p,v+'-'+r))
            for candidate in [('0',v,'1'),('0',v,r),('0',v,'0.5.rc1'),('0',v+'~rc1','8')]:
                self.assertFalse(plan(p,candidate,query=provider)[0])
            self.assertTrue(plan(p,('0',v,str(int(r)+1)),query=provider)[0])
            provider.assert_called_with('build/list/',ownername='pdenams',projectname='applications',packagename=p)
    def test_live_highest_and_branch_guard(self):
        p='mirivue-kde'
        live=query(b(p,'1.3.0-4'),b(p,'1.4.0-2.fc45',2),b(p,'1.3.0-6',3,state='failed'))
        self.assertEqual(common_floor(p,live),('0','1.4.0','2'))
        self.assertFalse(plan(p,('0','1.4.0','2'),query=live)[0])
        self.assertFalse(plan(p,('0','1.4.0','3'),('0','1.4.0','3'),query=live)[0])
        self.assertTrue(plan(p,('0','1.4.0','4'),('0','1.4.0','3'),query=live)[0])
    def test_fail_closed(self):
        p='mirivue-kde'
        for provider in [query(),query(b('mirivue-gnome','1.0.8-3')),
                         query(b(p,'1.3.0-4',project='Mirivue-kde')),
                         query(b(p,'1.3.0-4',owner='other')),
                         query(b(p,'1.3.0-4',state='pending')),
                         query(b(p,'1.3.0-4'),meta={'limit':1}),
                         query(b(p,'1.3.0-0.1.rc1')),
                         query(b(p,'unrecognized')),
                         Mock(side_effect=TimeoutError())]:
            with self.subTest(provider=provider):
                with self.assertRaises((ValueError,TimeoutError)):
                    plan(p,('0','2.0.0','1'),query=provider)
    def test_no_network_for_rc(self):
        provider=Mock(side_effect=AssertionError())
        self.assertFalse(plan('mirivue-kde',('0','2.0.0','0.1.rc2'),query=provider)[0])
        provider.assert_not_called()
    def test_parse_dist_and_epoch(self):
        self.assertEqual(version_label('0:1.3.0-4.fc45'),('0','1.3.0','4'))
        self.assertEqual(version_label('1.0.8-2.1'),('0','1.0.8','2.1'))
if __name__ == '__main__': unittest.main()
