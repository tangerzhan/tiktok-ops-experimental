"""Small standalone Notion adapter; never retries an ambiguous create."""
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

def rt(text):
    return [{'type':'text','text':{'content':str(text)[i:i+2000]}} for i in range(0,len(str(text)),2000)]

def save(path, value):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

class Run:
    def __init__(self, project=None):
        self.token=os.environ.get('NOTION_TOKEN')
        if not self.token: raise RuntimeError('Set NOTION_TOKEN in the local process environment')

    def notion(self, method, endpoint, json=None):
        import json as codec
        request=Request('https://api.notion.com/v1/'+endpoint,
            data=codec.dumps(json,ensure_ascii=False).encode('utf-8') if json is not None else None,
            method=method, headers={'Authorization':'Bearer '+self.token,
                'Notion-Version':'2025-09-03','Content-Type':'application/json'})
        try:
            with urlopen(request,timeout=30) as response:
                return codec.load(response)
        except HTTPError as error:
            # No token, request body, or raw remote response in logs.
            raise RuntimeError(f'Notion HTTP {error.code}; reconcile before retrying a create') from None
