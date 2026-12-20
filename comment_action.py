"""Single reviewed comment execution; reconciliation never clicks Submit."""
import argparse
import json
from datetime import datetime
from pathlib import Path
from playwright.sync_api import sync_playwright
from comment_store import CommentStore, video_id
from notion_social_log import Run,PROJECT,social_source,query_all,plain,write_activity,validate_schema

ROOT=Path(__file__).resolve().parent
from local_settings import config as local_config
ACCOUNT=''  # populated from this installation at execution time

def visible_comment(page,text):
    for node in page.get_by_text(text,exact=True).all():
        evidence=node.evaluate('''(e,account)=>{if(e.closest('[contenteditable="true"]'))return null;let n=e;for(let i=0;i<7&&n;i++,n=n.parentElement){if(n.querySelector('a[href="/@'+account+'"]') && n.innerText.length<1800)return n.innerText;}return null}''',ACCOUNT)
        if evidence: return evidence
    return None

def canonical_payload(payload):
    for key in ('原帖链接','回帖内容','中文摘要','板块 / 创作者','原帖标题'):
        if not payload.get(key): raise ValueError(f'Missing {key}')
    video_id(payload['原帖链接'])
    if not 3<=len(payload['回帖内容'].split())<=35:
        raise ValueError('Review comment length before submitting')
    payload=dict(payload)
    payload.update(平台='TikTok',账号=local_config()['account_label'],状态='已发布')
    return payload

def run_action(args):
    global ACCOUNT
    ACCOUNT=local_config().get('account_handle','')
    store=CommentStore()
    op=None
    try:
        if args.mode=='pending': return {'pending':store.pending()}
        if args.mode=='reconcile':
            op=args.operation
            row=store.get(op)
            if row['stage']=='prepared':
                store.abandon_prepared(op)
                return {'status':'no_candidate','sent':False,'verified':False,'notion_logged':False,'recovery_resolved':True,'summary':'Interrupted before submit began; candidate abandoned without posting.'}
            if row['stage']=='logged':
                return {'status':'no_candidate','sent':False,'verified':True,'notion_logged':True,'summary':'Already logged; no new send.'}
            payload=json.loads(row['payload'])
        else:
            payload=canonical_payload(json.loads(Path(args.payload).read_text('utf-8-sig')))
            if store.pending(): raise RuntimeError('Resolve pending operation first')
            from runner import load_json,STATE_PATH,CONFIG_PATH,parse_time,now_for
            from datetime import timedelta
            config=load_json(CONFIG_PATH)
            state=load_json(STATE_PATH)
            if not config.get('armed'): raise RuntimeError('Publishing is disarmed')
            current=state.get('platform_state',{}).get('tiktok',{})
            if current.get('human_action_required') or current.get('recovery_mode') in {'human','diagnose','reconcile'}:
                raise RuntimeError('Resolve account/reconciliation state before sending')
            last=parse_time(current.get('last_sent_at'))
            if last and now_for(config)<last+timedelta(minutes=config['platform_intervals']['tiktok']['minimum_minutes']):
                raise RuntimeError('Minimum send interval has not elapsed')
            counts=state.get('sent_today',{})
            if counts.get('date')==now_for(config).date().isoformat() and counts.get('tiktok',0)>=config['daily_targets']['tiktok']['maximum']:
                raise RuntimeError('Daily maximum reached')
        run=Run(PROJECT)
        _,dsid=social_source(run)
        schema=run.notion('GET',f'data_sources/{dsid}')
        validate_schema(schema)
        rows=query_all(run,dsid)
        if args.mode=='send':
            for r in rows:
                try: duplicate=video_id(plain(r['properties'].get('原帖链接',{})) or '')==video_id(payload['原帖链接'])
                except ValueError: duplicate=False
                if duplicate: raise RuntimeError('Video already logged; choose another candidate')
        if args.mode=='send' or store.get(op)['stage']!='verified':
            with sync_playwright() as p:
                b=p.chromium.connect_over_cdp(local_config()['browser_url'],timeout=10000)
                page=next(x for c in b.contexts for x in c.pages if f"/video/{video_id(payload['原帖链接'])}" in x.url)
                page.set_viewport_size({'width':1440,'height':1000})
                page.evaluate('''()=>document.querySelectorAll('video,audio').forEach(v=>{v.muted=true;v.volume=0;v.pause()})''')
                assert page.locator(f'a[href="/@{ACCOUNT}"][data-e2e="nav-profile"], a[href="/@{ACCOUNT}"][aria-label="主页"]').count(), 'Account must match navigation profile'
                if args.mode=='send':
                    if visible_comment(page,payload['回帖内容']): raise RuntimeError('Comment already visible; do not submit')
                    like=page.locator('[data-e2e="browse-like-icon"], [data-e2e="like-icon"]').filter(visible=True).first
                    assert like.evaluate('e=>e.closest("[aria-pressed]")?.getAttribute("aria-pressed")')=='true', 'Verify ordinary like first'
                    editor=page.locator('[contenteditable="true"]').filter(visible=True).first
                    assert not editor.inner_text().strip(), 'Unexpected draft; do not overwrite'
                    editor.fill(payload['回帖内容'])
                    assert editor.inner_text()==payload['回帖内容']
                    button=page.locator('[data-e2e="comment-post"]').filter(visible=True).first
                    button.click(trial=True,timeout=5000)
                    op=store.reserve(ACCOUNT,payload)
                    store.begin(op)  # Durable before clicking, including any timeout.
                    button.click(timeout=5000)
                    page.wait_for_timeout(3500)
                evidence=visible_comment(page,payload['回帖内容'])
                if not evidence: raise RuntimeError('Exact author/comment not verified; no second submit')
                store.verify(op,payload['回帖内容'],ACCOUNT,evidence)
        row=store.get(op)
        at=datetime.fromisoformat(row['submitted_at'])
        payload.update({'回帖时间':at.strftime('%Y-%m-%d'),'精确时间（上海时区）':at.strftime('%Y-%m-%d %H:%M:%S')})
        payload.setdefault('回帖链接',payload['原帖链接'])
        payload.setdefault('记录标题',f"TikTok｜@{payload['板块 / 创作者'].lstrip('@')}｜{at:%Y-%m-%d}")
        out=write_activity(run,dsid,schema,payload,rows)
        (ROOT/'logs'/f"notion_{out['sequence']}.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
        store.logged(op,out['sequence'])
        return {'status':'sent' if args.mode=='send' else 'no_candidate','sent':args.mode=='send','verified':True,'notion_logged':True,'recovery_resolved':True,'platform':'tiktok','human_action_reason':'','summary':f"{out['sequence']} 已核对评论并同步记录。",'operation':op}
    except Exception as e:
        row=store.get(op) if op is not None else None
        return {'status':'error','sent':bool(args.mode=='send' and row and row['stage'] in ('verified','logged')),'verified':bool(row and row['stage'] in ('verified','logged')),'notion_logged':bool(row and row['stage']=='logged'),'recovery_resolved':False,'platform':'tiktok','human_action_reason':'','summary':str(e)[:700],'operation':op}
    finally: store.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['send','reconcile','pending'])
    parser.add_argument('--payload')
    parser.add_argument('--operation',type=int)
    args=parser.parse_args()
    from runner import acquire_lock
    lock=acquire_lock(allow_parent_lease=True)
    if lock is None: raise SystemExit('Another worker owns the account')
    try: print(json.dumps(run_action(args),ensure_ascii=False))
    finally: lock.close()
