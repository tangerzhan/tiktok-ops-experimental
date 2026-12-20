import argparse
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from notion_client import Run, rt, save
PROJECT = ROOT


def title_of(obj):
    return "".join(x.get("plain_text", "") for x in obj.get("title", []))


def social_source(run):
    from local_settings import config
    dsid=config().get('notion_data_source_id')
    if not dsid: raise RuntimeError('Configure notion_data_source_id first')
    return run.notion('GET',f'data_sources/{dsid}'),dsid


def plain(prop):
    typ = prop.get("type")
    value = prop.get(typ)
    if typ in {"title", "rich_text"}:
        return "".join(x.get("plain_text", "") for x in value or [])
    if typ in {"select", "status"}:
        return (value or {}).get("name", "")
    if typ == "number":
        return value
    if typ == "url":
        return value
    if typ == "date":
        return (value or {}).get("start", "")
    return value


def query_all(run, dsid):
    rows, cursor = [], None
    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        batch = run.notion("POST", f"data_sources/{dsid}/query", json=body)
        rows.extend(batch.get("results", []))
        if not batch.get("has_more"):
            return rows
        cursor = batch["next_cursor"]


def value(kind, data):
    if kind == "title": return {"title": rt(data)}
    if kind == "rich_text": return {"rich_text": rt(data)}
    if kind == "number": return {"number": data}
    if kind == "url": return {"url": data}
    if kind in {"select", "status"}: return {kind: {"name": data}}
    if kind == "date": return {"date": {"start": data}}
    raise RuntimeError(f"Unsupported Notion property type: {kind}")


def normalize_payload(payload):
    """Keep the date column date-only; seconds live in the existing text column."""
    payload = dict(payload)
    if payload.get('回帖时间'):
        payload['回帖时间'] = str(payload['回帖时间'])[:10]
    return payload


def validate_schema(schema):
    required = {'记录标题': {'title'}, '序号': {'rich_text'},
        '原帖链接': {'url'}, '回帖链接': {'url'}, '回帖内容': {'rich_text'},
        '账号': {'rich_text'}, '中文摘要': {'rich_text'}, '板块 / 创作者': {'rich_text'},
        '原帖标题': {'rich_text'}, '备注': {'rich_text'}, '平台': {'rich_text', 'select'},
        '回帖时间': {'date'}, '精确时间（上海时区）': {'rich_text'},
        '回帖前评论数': {'number'}, '状态': {'select', 'status', 'rich_text'}}
    invalid=[key for key, types in required.items()
             if schema.get('properties',{}).get(key,{}).get('type') not in types]
    if invalid: raise RuntimeError('Fix Notion columns before publishing: '+', '.join(invalid))


def write_activity(run, dsid, schema, payload, rows=None, create=True, journal_dir=None):
    """Reconcile a successful POST on retry instead of creating a second row."""
    from comment_store import video_id
    payload=normalize_payload(payload)
    rows=query_all(run, dsid) if rows is None else rows
    target=video_id(payload['原帖链接'])
    matches=[]
    for row in rows:
        url=plain(row['properties'].get('原帖链接',{}))
        try: same=video_id(url or '')==target
        except ValueError: same=False
        if same: matches.append(row)
    if len(matches)>1: raise RuntimeError('Multiple records for this video; reconcile without creating')
    if matches:
        page=matches[0]
        if plain(page['properties'].get('回帖内容',{}))!=payload['回帖内容']:
            raise RuntimeError('Video already has a different comment; do not overwrite or create')
        payload['序号']=plain(page['properties'].get('序号',{}))
    else:
        if not create: raise RuntimeError('No matching record to verify')
        attempts=Path(journal_dir) if journal_dir is not None else ROOT/'logs'/'notion_attempts'
        attempts.mkdir(parents=True,exist_ok=True)
        attempt_path=attempts/f'{target}.json'
        if attempt_path.exists():
            raise RuntimeError('Prior Notion create outcome is uncertain; locate existing record, never repeat POST')
        numbers=[re.search(r'(\d+)$',str(plain(r['properties'].get('序号',{})) or '')) for r in rows]
        payload['序号']=f"T-{max([int(m.group(1)) for m in numbers if m]+[0])+1:03d}"
        creator=str(payload['板块 / 创作者']).lstrip('@')
        payload.setdefault('记录标题',f"TikTok｜@{creator}｜{payload['回帖时间']}")
        props={k:value(schema['properties'][k]['type'],v) for k,v in payload.items() if k in schema['properties'] and v is not None}
        with attempt_path.open('x',encoding='utf-8') as handle:
            json.dump({'video':target,'sequence':payload['序号'],'stage':'creating'},handle)
        page=run.notion('POST','pages',json={'parent':{'type':'data_source_id','data_source_id':dsid},'properties':props})
        attempt_path.write_text(json.dumps({'video':target,'page_id':page['id'],'stage':'created'}),encoding='utf-8')
    verified=run.notion('GET',f"pages/{page['id']}")
    actual={k:plain(v) for k,v in verified['properties'].items()}
    for k,v in payload.items():
        if k in schema['properties'] and v is not None and actual.get(k)!=v:
            raise RuntimeError(f'Existing record needs reconciliation for {k}; do not create another row')
    return {'verified':True,'page_id':page['id'],'url':page['url'],'sequence':actual['序号'],'properties':actual,'reused':bool(matches)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["inspect", "create", "verify"])
    ap.add_argument("--payload")
    args = ap.parse_args()
    run = Run(PROJECT)
    db, dsid = social_source(run)
    schema = run.notion("GET", f"data_sources/{dsid}")
    if args.mode == "inspect":
        rows = query_all(run, dsid)
        print(json.dumps({"database": title_of(db), "data_source_id": dsid,
                          "schema": {k: v["type"] for k, v in schema["properties"].items()},
                          "count": len(rows),
                          "recent": [{k: plain(v) for k, v in x["properties"].items()} for x in rows[-3:]]},
                         ensure_ascii=False))
        return
    payload = normalize_payload(json.loads(Path(args.payload).read_text("utf-8-sig")))
    out=write_activity(run,dsid,schema,payload,create=args.mode=='create')
    save(ROOT / 'logs' / f"notion_{out['sequence']}.json",out)
    print(json.dumps(out,ensure_ascii=False))
    return


if __name__ == "__main__":
    main()
