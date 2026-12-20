import copy
import json
import tempfile
import unittest
import subprocess
import sys
import shutil
from pathlib import Path
from unittest.mock import patch
from initialize import initialize, build_config
from worker_errors import execution_failure
from recovery import recovery_decision, selection_only_error

def profile():
    p=json.loads(Path(__file__).with_name('account-profile.example.json').read_text('utf-8'))
    p.update(confirmed_at='2026-12-20',public_identity='Story Studio',goal='Story discussion',tiktok_handle='@story_example')
    p['content']['core_topics']=['original fantasy stories']
    p['runtime'].update(timezone='Asia/Shanghai',daily_maximum=20,minimum_interval_minutes=25,maximum_interval_minutes=35,notion_data_source_id='a'*32)
    return p

class InstallationTests(unittest.TestCase):
    def test_disarmed_fresh_install_force_cannot_launch_worker(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for source in Path(__file__).parent.glob('*.py'):
                shutil.copy2(source,root/source.name)
            initialize(profile(),root)
            result=subprocess.run([sys.executable,str(root/'runner.py'),'run-once','--force','--platform','tiktok'],cwd=root,capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('disarmed',result.stdout)
            self.assertEqual(list((root/'logs').iterdir()),[])
    def test_missing_notion_schema_is_rejected_before_publish(self):
        from notion_social_log import validate_schema
        with self.assertRaises(RuntimeError): validate_schema({'properties':{}})
    def test_fresh_install_and_no_state_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); initialize(profile(),root)
            config=json.loads((root/'config.json').read_text('utf-8'))
            self.assertFalse(config['armed'])
            self.assertEqual(config['account_handle'],'story_example')
            with self.assertRaises(RuntimeError): initialize(profile(),root)
    def test_reject_incomplete_or_unsafe_configuration(self):
        for key,value in [('browser_url','http://public.example:9333'),('daily_maximum',200),('minimum_interval_minutes',1)]:
            p=profile();p['runtime'][key]=value
            with self.assertRaises(ValueError): build_config(p)
        p=profile();p['confirmed_at']=None
        with self.assertRaises(ValueError): build_config(p)
    def test_executor_outage_is_not_selection_or_platform_limit(self):
        for text in ['workspace routing discovery failed','Responses WebSocket chatgpt.com unexpected status 403 Forbidden']:
            r=execution_failure(text,1,'test.jsonl')
            self.assertEqual(r['failure_kind'],'executor_connection')
            self.assertFalse(selection_only_error(r,[],True))
            self.assertEqual(recovery_decision(r,{},True)['delay'],15)

if __name__=='__main__': unittest.main()
