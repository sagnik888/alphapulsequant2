"""Constrained historical-cache diagnostic. NOT the AlphaPulse swing strategy backtest.

Uses only the five NSE stock tokens present with 15-minute bars in the bundled
SQLite cache. No network, synthetic prices, paper order placement, or claimed alpha.
Rules are fixed before reading outcomes: first four 15m bars form the opening
range; earliest close above high after 10:15; enter at next 15m OPEN;
stop opening-range low; target 1.5R; stop first when ambiguous; square off at
last observed bar. Exclude incomplete/irregular sessions, volume <= 0,
non-positive 1R. No intra-bar fill assumptions from same-bar signal close.
This is a reproducibility/coverage diagnostic, not an independent data audit.
"""
from __future__ import annotations
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import csv, json, sqlite3, statistics

IST=ZoneInfo('Asia/Kolkata')
TOKENS={'2885':'RELIANCE','3045':'SBIN','1594':'INFY','11536':'TCS','1660':'ITC'}
ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/'haiku_market_cache.sqlite3'


def study(cache_path=DB, cost_bps=25.0):
    con=sqlite3.connect(str(cache_path))
    con.row_factory=sqlite3.Row
    stats=Counter();trades=[]
    for token,name in TOKENS.items():
        days={}
        rows=con.execute('SELECT time,open,high,low,close,volume,source FROM bars WHERE exchange=? AND token=? AND timeframe=? ORDER BY time',('NSE',token,'15m'))
        for row in rows:
            t=datetime.fromisoformat(row['time'].replace('Z','+00:00')).astimezone(IST)
            days.setdefault(str(t.date()),[]).append((t,row))
        for date, bars in sorted(days.items()):
            stats['sessions_seen']+=1
            if any(row['source']!='ANGELONE_HISTORICAL' for _,row in bars):
                stats['unknown_source']+=1;continue
            # Require first hour 09:15-10:15 and most regular-session candles.
            b={t.strftime('%H:%M'): (t,row) for t,row in bars}
            opening=['09:15','09:30','09:45','10:00']
            if len(b)<20 or any(x not in b for x in opening) or '15:15' not in b:
                stats['incomplete_session']+=1;continue
            if any(any(row[k] is None for k in ('open','high','low','close','volume'))
                   or row['low']>min(row['open'],row['close'])
                   or row['high']<max(row['open'],row['close']) or row['volume']<0
                   for _,row in bars):
                stats['invalid_candle']+=1;continue
            ors=[b[x][1] for x in opening]
            if any(row['volume']<=0 for row in ors):
                stats['zero_open_volume']+=1;continue
            or_hi=max(float(row['high']) for row in ors)
            or_low=min(float(row['low']) for row in ors)
            seq=sorted((t,row) for t,row in bars if t.strftime('%H:%M')>='10:15')
            stats['eligible_sessions']+=1
            for i,(t,bar) in enumerate(seq[:-1]):
                if float(bar['close'])<=or_hi or float(bar['volume'])<=0:
                    continue
                entry_t,entry_bar=seq[i+1]
                if float(entry_bar['volume'])<=0:
                    continue
                entry=float(entry_bar['open']);risk=entry-or_low
                if risk<=0 or risk/entry>0.12:
                    stats['invalid_entry_geometry']+=1;continue
                stop=or_low;target=entry+1.5*risk
                end=float(seq[-1][1]['close']);why='EOD'
                # Entry is at the subsequent candle OPEN, so stop/target may
                # be hit in entry candle; without ticks, stop takes precedence.
                for _,q in seq[i+1:]:
                    if float(q['low'])<=stop:
                        end=min(float(q['open']),stop);why='STOP';break
                    if float(q['high'])>=target:
                        end=max(float(q['open']),target);why='TARGET';break
                gross=100.0*(end-entry)/entry
                net=gross-cost_bps/100.0
                trades.append({'date':date,'token':token,'symbol':name,
                    'entry_time_ist':entry_t.isoformat(),'entry':round(entry,4),
                    'stop':round(stop,4),'target':round(target,4),'exit':round(end,4),
                    'exit_reason':why,'gross_return_pct':round(gross,5),
                    'net_return_pct_at_cost_scenario':round(net,5),
                    'cost_bps_roundtrip':cost_bps})
                stats['signals']+=1
                break
    con.close()
    trades.sort(key=lambda x:(x['date'],x['symbol']))
    all_dates=sorted(set(t['date'] for t in trades))
    cut=all_dates[int(0.60*len(all_dates))] if len(all_dates)>5 else None
    def summarize(rows):
        if not rows:return {'n':0,'net_mean_pct':None,'net_win_rate_pct':None,'net_median_pct':None}
        net=[t['net_return_pct_at_cost_scenario'] for t in rows]
        return {'n':len(rows),'net_mean_pct':round(statistics.mean(net),4),
                'net_median_pct':round(statistics.median(net),4),
                'net_win_rate_pct':round(100*sum(x>0 for x in net)/len(net),2),
                'gross_mean_pct':round(statistics.mean(t['gross_return_pct'] for t in rows),4)}
    result={
        'dataset':'bundled unverified ANGELONE_HISTORICAL 15m cache',
        'strategy':'illustrative long-only first-hour range breakout; NOT Stage2/VCP or production scanner',
        'cost_scenario_roundtrip_bps':cost_bps,
        'samples_by_symbol':{name:summarize([t for t in trades if t['symbol']==name]) for name in TOKENS.values()},
        'all_trades':summarize(trades),
        'in_sample':summarize([t for t in trades if cut and t['date']<cut]),
        'out_of_sample':summarize([t for t in trades if cut and t['date']>=cut]),
        'oos_first_date':cut,
        'window':'2026-05-08 through 2026-11-04, depending on instrument',
        'quality_counters':dict(stats),
        'critical_limitations':[
            'Only 5 NSE equity tokens; no daily or weekly bars in bundled cache',
            'Unverified broker-historical source; no independent exchange tape or corporate-action proof',
            'No live depth, spreads, queue, partial fills, order acknowledgements or market impact',
            'Fixed 25 bps round-trip sensitivity; not actual contract-note charges',
            'Chronological partition only; no purged/embargoed walk-forward or strategy-selection correction',
            'One-trade-per-instrument-day research observations; no portfolio capital allocation',
            'No claim of out-of-sample predictive alpha or real-live trading readiness']}
    return result,trades


def main():
    result,trades=study()
    out=ROOT/'docs'/'backtest_cache_v723';out.mkdir(parents=True,exist_ok=True)
    (out/'diagnostic_summary.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    with (out/'diagnostic_trades.csv').open('w',newline='',encoding='utf-8') as f:
        if trades:
            w=csv.DictWriter(f,fieldnames=trades[0].keys());w.writeheader();w.writerows(trades)
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
