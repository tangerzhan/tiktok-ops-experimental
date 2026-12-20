import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from comment_store import CommentStore,video_id
from notion_social_log import write_activity
import runner
import contextlib
import io
from datetime import datetime
from zoneinfo import ZoneInfo

URL='https://www.tiktok.com/@creator/video/1234567890123456789'
PAYLOAD={'原帖链接':URL,'回帖内容':'the green lamp looks so lovely here','回帖时间':'2026-12-18','板块 / 创作者':'@creator'}

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=CommentStore(Path(self.tmp.name)/'test.sqlite')
    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()
    def test_crash_after_begin_blocks_repeat_and_next_video(self):
        op=self.store.reserve('brand',PAYLOAD)
        self.store.begin(op)
        self.store.close()
        self.store=CommentStore(Path(self.tmp.name)/'test.sqlite')
        with self.assertRaises(RuntimeError): self.store.begin(op)
        with self.assertRaises(RuntimeError): self.store.reserve('brand',{**PAYLOAD,'原帖链接':URL[:-1]+'0'})
        self.assertEqual(self.store.pending()[0]['stage'],'submitting')
    def test_wrong_author_cannot_verify(self):
        op=self.store.reserve('brand',PAYLOAD)
        self.store.begin(op)
        with self.assertRaises(ValueError): self.store.verify(op,PAYLOAD['回帖内容'],'other','visible')
    def test_notion_failure_keeps_verified_stage(self):
        op=self.store.reserve('brand',PAYLOAD)
        self.store.begin(op)
        self.store.verify(op,PAYLOAD['回帖内容'],'brand','author and exact text')
        self.assertEqual(self.store.pending()[0]['stage'],'verified')
        self.store.logged(op,'T-135')
        self.assertEqual(self.store.pending(),[])
        with self.assertRaises(Exception): self.store.reserve('brand',{**PAYLOAD,'原帖链接':URL+'?comment_id=55'})
    def test_url_query_does_not_change_dedup_key(self):
        self.assertEqual(video_id(URL),video_id(URL+'?x=1'))
    def test_only_unattempted_operation_can_be_abandoned(self):
        op=self.store.reserve('brand',PAYLOAD)
        self.store.abandon_prepared(op)
        self.assertEqual(self.store.pending(),[])
        other=self.store.reserve('brand',{**PAYLOAD,'原帖链接':URL[:-1]+'0'})
        self.store.begin(other)
        with self.assertRaises(RuntimeError): self.store.abandon_prepared(other)

def property_value(kind,v):
    if kind=='url': return {'type':kind,kind:v}
    if kind=='date': return {'type':kind,kind:{'start':v}}
    return {'type':kind,kind:[{'plain_text':v}]}

class FakeNotion:
    def __init__(self,payload,fail_post=False):
        self.calls=[]
        self.fail_post=fail_post
        self.schema={'properties':{k:{'type':'date' if k=='回帖时间' else 'url' if k=='原帖链接' else 'rich_text'} for k in [*payload,'序号','记录标题']}}
        p={**payload,'序号':'T-135','记录标题':'TikTok｜@creator｜2026-12-18'}
        self.page={'id':'page','url':'https://notion.example/page','properties':{k:property_value(self.schema['properties'][k]['type'],v) for k,v in p.items()}}
    def notion(self,method,path,**kwargs):
        self.calls.append((method,path))
        if method=='POST' and self.fail_post: raise TimeoutError('Outcome unknown')
        return self.page

class NotionTests(unittest.TestCase):
    def test_existing_record_readback_does_not_post(self):
        api=FakeNotion(PAYLOAD)
        out=write_activity(api,'ds',api.schema,PAYLOAD,[api.page])
        self.assertTrue(out['reused'])
        self.assertFalse(any(m=='POST' for m,p in api.calls))
    def test_different_text_same_video_is_rejected(self):
        api=FakeNotion(PAYLOAD)
        with self.assertRaises(RuntimeError): write_activity(api,'ds',api.schema,{**PAYLOAD,'回帖内容':'different'},[api.page])
        self.assertEqual(api.calls,[])
    def test_timeout_then_missing_query_result_does_not_create_again(self):
        api=FakeNotion(PAYLOAD,True)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(TimeoutError): write_activity(api,'ds',api.schema,PAYLOAD,[],journal_dir=tmp)
            with self.assertRaises(RuntimeError): write_activity(api,'ds',api.schema,PAYLOAD,[],journal_dir=tmp)
            self.assertEqual(api.calls.count(('POST','pages')),1)
            # Once Notion exposes the existing row, reconciliation succeeds.
            api.fail_post=False
            self.assertTrue(write_activity(api,'ds',api.schema,PAYLOAD,[api.page],journal_dir=tmp)['verified'])

class CountingTests(unittest.TestCase):
    def test_only_unsubmitted_selection_gets_same_round_continuation(self):
        for submitted,expected in [(False,2),(True,1)]:
            with self.subTest(submitted=submitted),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                config={'armed':True,'durable_comment_protocol':True,'timezone':'Asia/Shanghai','platforms':['tiktok'],'active_windows':[['00:00','23:59']],'daily_targets':{'tiktok':{'maximum':20}},'platform_intervals':{'tiktok':{'minimum_minutes':25,'maximum_minutes':35}}}
                (root/'config.json').write_text(json.dumps(config))
                (root/'state.json').write_text(json.dumps({'platform_state':{'tiktok':{'last_sent_at':'2026-12-17T00:00:00+08:00','next_send_at':None}}}))
                result={'status':'error','sent':False,'verified':False,'notion_logged':False,'summary':'Selection incomplete','recovery_resolved':False}
                with patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG_PATH',root/'config.json'),patch.object(runner,'STATE_PATH',root/'state.json'),patch.object(runner,'history_index',return_value={'files':{}}),patch.object(runner,'pending_operations',return_value=[]),patch.object(runner,'attempted_since',return_value=submitted),patch.object(runner,'run_with_browser_failover',return_value=result) as worker,contextlib.redirect_stdout(io.StringIO()):
                    runner.run_once(True,'tiktok')
                self.assertEqual(worker.call_count,expected)
                state=json.loads((root/'state.json').read_text(encoding='utf-8'))
                self.assertEqual(state['platform_state']['tiktok']['recovery_mode'],'reconcile' if submitted else 'retry')

    def test_confirmed_comment_sync_failure_does_not_require_human_or_count_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            config={'armed':True,'timezone':'Asia/Shanghai','platforms':['tiktok'],'active_windows':[['00:00','23:59']],'daily_targets':{'tiktok':{'maximum':20}},'platform_intervals':{'tiktok':{'minimum_minutes':25,'maximum_minutes':35}}}
            (root/'config.json').write_text(json.dumps(config))
            (root/'state.json').write_text(json.dumps({'platform_state':{'tiktok':{'last_sent_at':'2026-12-17T00:00:00+08:00','next_send_at':None}}}))
            result={'status':'error','sent':True,'verified':True,'notion_logged':False,'summary':'Notion unavailable','recovery_resolved':False}
            with patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG_PATH',root/'config.json'),patch.object(runner,'STATE_PATH',root/'state.json'),patch.object(runner,'history_index',return_value={'files':{}}),patch.object(runner,'pending_operations',return_value=[]),patch.object(runner,'now_for',return_value=datetime(2026,12,18,12,tzinfo=ZoneInfo('Asia/Shanghai'))),patch.object(runner,'run_with_browser_failover',return_value=result),contextlib.redirect_stdout(io.StringIO()):
                runner.run_once(True,'tiktok')
            state=json.loads((root/'state.json').read_text(encoding='utf-8'))
            current=state['platform_state']['tiktok']
            self.assertTrue(current['last_result']['verified'])
            self.assertFalse(current['human_action_required'])
            self.assertEqual(current['recovery_mode'],'reconcile')
            self.assertEqual(state['sent_today']['tiktok'],0)

    def test_recovery_counts_once_on_actual_send_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'result_20261219_000100_tiktok.json').write_text(json.dumps({'platform':'tiktok','sent':True,'verified':True,'notion_logged':True,'summary':'T-135'}))
            (root/'notion_T-135.json').write_text(json.dumps({'verified':True,'sequence':'T-135','properties':{'精确时间（上海时区）':'2026-12-18 23:59:58'}}))
            with patch.object(runner,'LOG_DIR',root),patch.object(runner,'HISTORY_PATH',root/'index.json'):
                index=runner.history_index()
                counted=[e for e in index['files'].values() if e['ids']]
                self.assertEqual(len(counted),1)
                self.assertEqual(counted[0]['date'],'20261218')

if __name__=='__main__': unittest.main()
