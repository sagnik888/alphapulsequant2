"""Read-only, operator-mapped broker daily macro history; never infer a benchmark from a similarly named contract.

The provider instruments listed here must be exact source equivalents, not correlated
proxies (MCX INR crude futures are NOT Brent USD/barrel; USDINR CDS futures are NOT spot FX).
No credentials, tokens or guessed contract symbols are bundled.
"""
from __future__ import annotations
import json
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
import pandas as pd
from .metal_macro import METALS

BROKER_UNITS = {
    'brent_crude': ('USD/barrel', {'futures','index'}),
    'wti_crude': ('USD/barrel', {'futures','index'}),
    'natgas': ('USD/MMBtu', {'futures','index'}),
    'usdinr': ('INR/USD', {'spot','index'}),
    'us10y': ('pct', {'index','yield'}),
    'us_fed_irx': ('pct', {'index','yield'}),
    **{key:(spec['unit'],{'futures','index'}) for key,spec in METALS.items()},
}
VALID_EXCHANGES = {'NSE','BSE','MCX','CDS'}


def configured_macro_mappings() -> dict:
    """Only whitelisted fields; invalid entries fail closed and Yahoo can be tried."""
    raw = os.environ.get('MACRO_BROKER_MAP', '').strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    clean = {}
    for factor, providers in payload.items():
        if factor not in BROKER_UNITS or not isinstance(providers, dict):
            continue
        unit, allowed_kinds = BROKER_UNITS[factor]
        for provider in ('upstox', 'angelone'):
            rec = providers.get(provider)
            if not isinstance(rec, dict) or rec.get('unit') != unit or rec.get('kind') not in allowed_kinds:
                continue
            # A cross-market instrument must be the *same* physical benchmark in the
            # same currency/unit. Instrument identity is still operator-asserted.
            if rec.get('benchmark') != factor:
                continue
            if provider == 'upstox':
                key = rec.get('instrument_key', '')
                if not isinstance(key, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{2,25}\|[A-Za-z0-9._\-]{2,90}',key):
                    continue
                if factor in METALS and key.startswith('MCX_'):
                    continue  # INR MCX metal contracts cannot masquerade as international USD benchmarks
                clean.setdefault(factor,{})[provider]={'instrument_key':key,'unit':unit,'kind':rec['kind']}
            else:
                exch = rec.get('exchange'); token = str(rec.get('symboltoken',''))
                if exch not in VALID_EXCHANGES or not re.fullmatch(r'[0-9]{1,15}',token):
                    continue
                if factor in METALS and exch == 'MCX':
                    continue  # MCX quotes are INR contracts; no unit/FX conversion by assumption
                clean.setdefault(factor,{})[provider]={'exchange':exch,'symboltoken':token,'unit':unit,'kind':rec['kind']}
    return clean


def broker_daily_history(factor: str, provider: str, rec: dict, cfg=None) -> pd.DataFrame:
    """Returns actual dated exchange daily close observations. No synthetic prices."""
    from .data import ist_now
    today = ist_now().date()
    fromday=(today-timedelta(days=120)).isoformat()
    to_day=(today-timedelta(days=1)).isoformat()  # completed daily broker candles only
    if provider == 'upstox':
        from .data import UpstoxProvider
        if not os.environ.get('UPSTOX_ACCESS_TOKEN','').strip():
            raise RuntimeError('UPSTOX_AUTH_NOT_CONFIGURED')
        p=UpstoxProvider(cfg)
        rows=p._get(quote(rec['instrument_key'], safe=''), 'days','1',to_day,fromday)
    elif provider == 'angelone':
        from angel import Angel
        b=Angel()
        if not b.configured():
            raise RuntimeError('ANGELONE_AUTH_NOT_CONFIGURED')
        rows=b.historical(rec['exchange'],rec['symboltoken'],'ONE_DAY',
                          f'{fromday} 00:00',f'{to_day} 23:59')
    else:
        raise ValueError('BROKER_NOT_SUPPORTED')
    if not isinstance(rows,list) or not rows:
        return pd.DataFrame(columns=['close'])
    # Broker rows [timestamp,open,high,low,close,volume,...]. Never interpret
    # a quote without its true exchange/candle timestamp.
    times=[];values=[]
    for row in rows:
        if not isinstance(row,(list,tuple)) or len(row)<5:
            continue
        try:
            timestamp=pd.Timestamp(row[0])
            if timestamp.tzinfo is None:
                continue  # require timezone information, prevent date drift
            val=float(row[4])
        except (ValueError,TypeError,OverflowError):
            continue
        times.append(timestamp.tz_convert('Asia/Kolkata').date())
        values.append(val)
    if not times:
        return pd.DataFrame(columns=['close'])
    df=pd.DataFrame({'close': values},index=pd.to_datetime(times))
    return df[~df.index.duplicated(keep='last')].sort_index()


def yfinance_macro_history(ticker: str, cfg=None) -> pd.DataFrame:
    """Real Yahoo daily bars via yfinance as a fallback when direct V8 is blocked.

    Preserve the provider's own exchange-session date for US assets: an
    America/New_York daily bar must not be relabelled as tomorrow in India.
    No fabricated, forward-filled or extrapolated price observations.
    """
    from .ratelimit import get_limiter, clamp_utilization
    get_limiter('yahoo_batch',clamp_utilization(getattr(cfg,'api_utilization',0.95))).acquire()
    import yfinance as yf
    raw=yf.download(ticker,period='6mo',interval='1d',auto_adjust=False,
                    progress=False,threads=False)
    if raw is None or len(raw)==0:
        return pd.DataFrame(columns=['close'])
    df=raw.copy()
    if isinstance(df.columns,pd.MultiIndex):
        # Handles yfinance single-symbol Price/Ticker MultiIndex output.
        if ticker in df.columns.get_level_values(-1):
            df=df.xs(ticker,axis=1,level=-1)
        elif ticker in df.columns.get_level_values(0):
            df=df.xs(ticker,axis=1,level=0)
        else:
            return pd.DataFrame(columns=['close'])
    df.columns=[str(c).lower() for c in df.columns]
    if 'close' not in df:
        return pd.DataFrame(columns=['close'])
    idx=pd.to_datetime(df.index,errors='coerce')
    if getattr(idx,'tz',None) is not None:
        idx=idx.tz_localize(None)  # exchange-local date, not IST conversion
    df.index=idx.normalize()
    return df[['close']].sort_index()
