"""Bounded browser preparation. No likes, comments, login or challenge handling."""
import argparse
import json

MUTE = '''(()=>{const mute=()=>document.querySelectorAll('video,audio').forEach(v=>{v.muted=true;v.volume=0});new MutationObserver(mute).observe(document,{childList:true,subtree:true});mute()})()'''

def classify_page(snapshot):
    url=snapshot.get('url','')
    text=snapshot.get('text','').strip()
    if url.startswith('chrome-error:') or 'HTTP ERROR 403' in text:
        return {'ok':False,'reason':'document_load_failed'}
    if snapshot.get('captcha'):
        return {'ok':False,'reason':'human_verification'}
    if not text:
        return {'ok':False,'reason':'page_not_ready'}
    if not url.startswith('https://www.tiktok.com/'):
        return {'ok':False,'reason':'wrong_page'}
    return {'ok':True,'reason':''}

def inspect(prepare=False):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        from local_settings import config
        browser=p.chromium.connect_over_cdp(config().get('browser_url','http://127.0.0.1:9333'),timeout=8000)
        pages=[x for c in browser.contexts for x in c.pages]
        page=next((x for x in pages if 'tiktok.com' in x.url),None)
        if page is None:
            page=next((x for x in pages if x.url.startswith('chrome-error:')),None)
        if page is None: return {'ok':False,'reason':'missing_tiktok_tab'}
        if prepare:
            # TikTok's desktop detail panel can extend beyond a 1036px viewport.
            # Native window size survives a short-lived CDP client disconnect;
            # Playwright's viewport emulation does not.
            cdp=page.context.new_cdp_session(page)
            window=cdp.send('Browser.getWindowForTarget')
            if window.get('bounds', {}).get('windowState') in ('minimized', 'fullscreen'):
                cdp.send('Browser.setWindowBounds',{'windowId':window['windowId'],'bounds':{'windowState':'normal'}})
            cdp.send('Browser.setWindowBounds',{'windowId':window['windowId'],'bounds':{'windowState':'maximized'}})
            page.context.add_init_script(MUTE)
            page.evaluate(MUTE)
            if page.url.startswith('chrome-error:'):
                page.goto('https://www.tiktok.com/',wait_until='domcontentloaded',timeout=15000)
            try:
                page.wait_for_function('document.body && document.body.innerText.trim().length>0',timeout=15000)
            except Exception:
                pass
        snapshot=page.evaluate('''()=>({url:location.href,ready:document.readyState,text:document.body?.innerText.slice(0,1200)||'',captcha:!!document.querySelector('#captcha_close_button'),viewport:{width:innerWidth,height:innerHeight},media:[...document.querySelectorAll('video,audio')].map(v=>({muted:v.muted,volume:v.volume}))})''')
        result=classify_page(snapshot)
        snapshot.pop('text',None)
        return {**result,'page':snapshot}

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--prepare',action='store_true')
    args=ap.parse_args()
    try: print(json.dumps(inspect(args.prepare),ensure_ascii=False))
    except Exception as e: print(json.dumps({'ok':False,'reason':'browser_error','error':str(e)[:500]},ensure_ascii=False))
