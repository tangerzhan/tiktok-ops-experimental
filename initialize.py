"""Create one local installation from its confirmed account profile."""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parent

def build_config(profile, root=ROOT):
    for key in ('confirmed_at','public_identity','goal'):
        if not profile.get(key): raise ValueError(f'Complete {key} before initialization')
    handle=profile.get('tiktok_handle','').lstrip('@')
    if not re.fullmatch(r'[A-Za-z0-9_.]{2,24}',handle) or handle=='replace-me':
        raise ValueError('Set the actual TikTok handle')
    if not profile.get('content',{}).get('core_topics'): raise ValueError('Define core topics')
    runtime=profile['runtime']
    ZoneInfo(runtime['timezone'])
    low,high=runtime['minimum_interval_minutes'],runtime['maximum_interval_minutes']
    if not isinstance(low,int) or not isinstance(high,int) or low<25 or high<low:
        raise ValueError('Use an interval of at least 25 minutes, with maximum >= minimum')
    maximum=runtime['daily_maximum']
    if not isinstance(maximum,int) or not 1<=maximum<=20: raise ValueError('Daily maximum must be 1–20')
    dsid=runtime.get('notion_data_source_id','')
    if not re.fullmatch(r'[a-fA-F0-9-]{32,36}',dsid): raise ValueError('Set a Notion data source ID')
    url=runtime.get('browser_url','http://127.0.0.1:9333')
    parsed=urlsplit(url)
    if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.username or parsed.password:
        raise ValueError('Use a local loopback Chrome debugging endpoint')
    return {'armed':False,'timezone':runtime['timezone'],'poll_minutes':5,
        'platforms':['tiktok'],'platform_intervals':{'tiktok':{'minimum_minutes':low,'maximum_minutes':high}},
        'daily_targets':{'tiktok':{'maximum':maximum}},'active_windows':[['00:00','23:59']],
        'workspace':str(root),'codex_command':runtime.get('codex_command','codex.cmd'),
        'browser_url':url,'account_handle':handle,'account_label':profile['public_identity']+' / @'+handle,
        'notion_data_source_id':dsid,'model':'','pause_minutes_after_human_block':60,
        'prompt_file':'prompt.md','result_schema_file':'result.schema.json','durable_comment_protocol':True,
        'browser_channels':[{'name':'local_chrome','mcp_args':['-y','chrome-devtools-mcp','--browserUrl='+url,'--no-usage-statistics']}]}

def initialize(profile,root=ROOT):
    root=Path(root)
    if (root/'config.json').exists() or (root/'state.json').exists():
        raise RuntimeError('Already initialized; preserve the existing state and ledger')
    config=build_config(profile,root)
    (root/'.tiktok-ops').mkdir(parents=True,exist_ok=True)
    (root/'logs').mkdir(exist_ok=True)
    for path,data in [(root/'.tiktok-ops'/'profile.json',profile),(root/'config.json',config),(root/'state.json',{})]:
        path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--profile',required=True)
    args=parser.parse_args()
    initialize(json.loads(Path(args.profile).read_text('utf-8-sig')))
    print('Initialized, publishing disabled. Read INSTALL.md before arming.')
