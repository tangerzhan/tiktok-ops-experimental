"""Durable submission ledger. An uncertain submission is never retried blindly."""
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

DB = Path(__file__).with_name('comments.sqlite3')

def video_id(url):
    parsed = urlsplit(url)
    if parsed.hostname not in {'www.tiktok.com', 'tiktok.com'}:
        raise ValueError('Expected a TikTok video URL')
    match = re.search(r'/video/(\d+)', parsed.path)
    if not match:
        raise ValueError('Expected canonical video URL, not a feed or short link')
    return match[1]

def timestamp():
    from local_settings import config
    return datetime.now(ZoneInfo(config().get('timezone','Asia/Shanghai'))).isoformat()

class CommentStore:
    def __init__(self, path=DB):
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('''CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY, account TEXT NOT NULL, video TEXT NOT NULL,
            payload TEXT NOT NULL, stage TEXT NOT NULL, created_at TEXT NOT NULL,
            submitted_at TEXT, evidence TEXT, record_id TEXT,
            UNIQUE(account, video))''')
        self.db.commit()

    def close(self):
        self.db.close()

    def pending(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM comments WHERE stage NOT IN ('logged','abandoned') ORDER BY id")]

    def attempted_since(self, since):
        return bool(self.db.execute('SELECT 1 FROM comments WHERE submitted_at>=? LIMIT 1',(since,)).fetchone())

    def reserve(self, account, payload):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            if self.db.execute("SELECT 1 FROM comments WHERE account=? AND stage NOT IN ('logged','abandoned')", (account,)).fetchone():
                raise RuntimeError('Reconcile the existing operation before a new send')
            cur=self.db.execute('INSERT INTO comments(account,video,payload,stage,created_at) VALUES(?,?,?,?,?)',
                (account,video_id(payload['原帖链接']),json.dumps(payload,ensure_ascii=False),'prepared',timestamp()))
            self.db.commit()
            return cur.lastrowid
        except Exception:
            self.db.rollback()
            raise

    def get(self, op):
        row=self.db.execute('SELECT * FROM comments WHERE id=?',(op,)).fetchone()
        if row is None: raise ValueError('Unknown operation')
        return dict(row)

    def begin(self, op):
        at=timestamp()
        with self.db:
            cur=self.db.execute("UPDATE comments SET stage='submitting',submitted_at=? WHERE id=? AND stage='prepared'",(at,op))
            if cur.rowcount!=1: raise RuntimeError('Already attempted; verify instead of submitting again')
        return at

    def verify(self, op, text, account, evidence):
        row=self.get(op)
        if account!=row['account'] or text!=json.loads(row['payload'])['回帖内容'] or not evidence:
            raise ValueError('Comment author/text evidence does not match')
        with self.db:
            cur=self.db.execute("UPDATE comments SET stage='verified',evidence=? WHERE id=? AND stage IN ('submitting','verified')",(evidence,op))
            if cur.rowcount!=1: raise RuntimeError('Cannot verify an unsubmitted operation')

    def logged(self, op, record_id):
        if not re.fullmatch(r'T-\d+',record_id): raise ValueError('Invalid Notion sequence')
        with self.db:
            cur=self.db.execute("UPDATE comments SET stage='logged',record_id=? WHERE id=? AND stage='verified'",(record_id,op))
            if cur.rowcount!=1: raise RuntimeError('Verify the comment before logging completion')

    def abandon_prepared(self, op):
        # Only this stage proves the submission boundary was never crossed.
        with self.db:
            cur=self.db.execute("UPDATE comments SET stage='abandoned' WHERE id=? AND stage='prepared'",(op,))
            if cur.rowcount!=1: raise RuntimeError('Cannot abandon an attempted submission')
