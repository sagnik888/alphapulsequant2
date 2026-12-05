"""Evidence-first cash equity research candidate decisions (not executable orders).

Accepted/rejected/abstained decisions have immutable IDs and source hashes;
no entry in this table bypasses the paper RMS or implies a calibrated win chance.
"""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
import re
import sqlite3

TRACKS={'COMPOUNDER','MULTIBAGGER','TURNAROUND','VALUE','SWING','INTRADAY'}
STATES={'ACCEPTED','REJECTED','ABSTAINED'}
SIDES={'LONG','EXIT','NONE'}


def initialize(c:sqlite3.Connection):
    c.execute('''CREATE TABLE IF NOT EXISTS cash_research_decisions (
      decision_id TEXT PRIMARY KEY, logged_utc TEXT NOT NULL, event_time_utc TEXT NOT NULL,
      symbol TEXT NOT NULL, track TEXT NOT NULL, decision TEXT NOT NULL,
      side TEXT NOT NULL, explanation TEXT NOT NULL, source_ref TEXT NOT NULL,
      source_sha256 TEXT NOT NULL, feature_sha256 TEXT NOT NULL,
      abstention_reason TEXT NOT NULL, future_outcome_status TEXT NOT NULL DEFAULT 'NOT_OBSERVED',
      order_intent TEXT NOT NULL DEFAULT 'RESEARCH_ONLY')''')
    c.execute('CREATE INDEX IF NOT EXISTS ix_cash_research_decisions_at ON cash_research_decisions(logged_utc)')


def record(c:sqlite3.Connection, *, decision_id:str,symbol:str,track:str,decision:str,side:str,
           event_time_utc:str,source_ref:str,explanation:str,feature_snapshot:dict,
           abstention_reason:str='')->dict:
    initialize(c)
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{6,100}',decision_id):raise ValueError('Invalid immutable decision identifier')
    symbol=symbol.strip().upper().removesuffix('-EQ');track=track.upper();decision=decision.upper();side=side.upper()
    if not re.fullmatch(r'[A-Z0-9&._-]{1,32}',symbol):raise ValueError('Invalid symbol')
    if track not in TRACKS or decision not in STATES or side not in SIDES:raise ValueError('Invalid cash decision track/state/side')
    if not (5<=len(source_ref)<=500 and 8<=len(explanation)<=1600):raise ValueError('Source and explanation required')
    if decision=='ABSTAINED' and not abstention_reason:raise ValueError('Abstentions must be justified')
    if len(abstention_reason)>400:raise ValueError('Abstention reason too long')
    if not isinstance(feature_snapshot,dict) or len(feature_snapshot)>150:raise ValueError('Features must be a bounded structured snapshot')
    try:event=datetime.fromisoformat(event_time_utc.replace('Z','+00:00'))
    except (ValueError,TypeError):raise ValueError('Invalid event timestamp')
    if event.tzinfo is None:raise ValueError('Event timestamp must have timezone offset')
    now=datetime.now(timezone.utc)
    if event.astimezone(timezone.utc)>now:raise ValueError('Future event timestamp cannot be logged')
    content=json.dumps(feature_snapshot,sort_keys=True,default=str,separators=(',',':'))
    if len(content)>40_000:raise ValueError('Feature snapshot too large')
    s_hash=hashlib.sha256(source_ref.encode()).hexdigest()
    f_hash=hashlib.sha256(content.encode()).hexdigest()
    args=(decision_id,now.isoformat(),event.astimezone(timezone.utc).isoformat(),symbol,track,decision,side,
          explanation,source_ref,s_hash,f_hash,abstention_reason)
    existing=c.execute('SELECT decision_id,source_sha256,feature_sha256,decision FROM cash_research_decisions WHERE decision_id=?',(decision_id,)).fetchone()
    if existing:
        if (existing[1],existing[2],existing[3])!=(s_hash,f_hash,decision):raise ValueError('Decision ID reused with different evidence')
        return {'ok':True,'duplicate_suppressed':True,'decision_id':decision_id,'order_placed':False}
    c.execute('''INSERT INTO cash_research_decisions
      (decision_id,logged_utc,event_time_utc,symbol,track,decision,side,
       explanation,source_ref,source_sha256,feature_sha256,abstention_reason)
       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',args)
    return {'ok':True,'duplicate_suppressed':False,'decision_id':decision_id,'order_placed':False,
            'decision':decision,'status':'RESEARCH_ONLY_NOT_CALIBRATED'}


def report(c:sqlite3.Connection,limit:int=100)->dict:
    initialize(c);c.row_factory=sqlite3.Row
    rows=[dict(r) for r in c.execute('SELECT * FROM cash_research_decisions ORDER BY logged_utc DESC LIMIT ?',(limit,))]
    counts={r[0]:r[1] for r in c.execute('SELECT decision,COUNT(*) FROM cash_research_decisions GROUP BY decision')}
    return {'ok':True,'decisions':rows,'counts':counts,'outcomes_calibrated':False,
            'note':'Record only, no outcome labeling or success-rate claims until externally validated price path and OOS evidence'}
