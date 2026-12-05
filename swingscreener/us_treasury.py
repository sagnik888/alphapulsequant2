"""Dated US Treasury daily par yields from the publicly documented Treasury XML feed.

Provides 10-year and 3-month par yields (percentage points), NOT the Fed
policy rate and NOT the CBOE ^TNX / ^IRX futures quote. 3-month par yields
are a short-rate proxy; no unit substitution from bill discount rates.
"""
from __future__ import annotations

from datetime import date
from xml.etree import ElementTree as ET
import math
import pandas as pd
import requests

BASE_URL='https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml'
ALLOWED={'us10y':'BC_10YEAR','us_fed_irx':'BC_3MONTH'}


def _local(tag):return tag.rsplit('}',1)[-1].upper()


def parse_treasury_xml(xml: bytes, factor: str) -> pd.DataFrame:
    if factor not in ALLOWED:raise ValueError('UNSUPPORTED_TREASURY_FACTOR')
    if not isinstance(xml,bytes) or len(xml)>3_000_000 or len(xml)<100:
        raise ValueError('INVALID_TREASURY_RESPONSE_SIZE')
    root=ET.fromstring(xml)
    target=ALLOWED[factor]
    rows=[]
    # Atom entry/content/m:properties; namespace-independent without swallowing
    # unrelated metadata elements elsewhere in an Atom feed.
    for item in root.iter():
        if _local(item.tag)!='PROPERTIES':continue
        vals={_local(child.tag):child.text for child in item}
        day=vals.get('NEW_DATE')
        value=vals.get(target)
        if day is None or value is None:continue
        try:
            dt=pd.Timestamp(day).date();v=float(value)
        except (ValueError,TypeError,OverflowError):continue
        if math.isfinite(v) and .01<=v<=20:rows.append((dt,v))
    if not rows:return pd.DataFrame(columns=['close'])
    df=pd.DataFrame(rows,columns=['date','close'])
    # Two incompatible official rows for the same date must not be resolved
    # by arbitrary XML order. Official par yield data is 2 decimal places.
    group=df.groupby('date')['close']
    disagreements=(group.max()-group.min())>0.005
    if disagreements.any():
        df=df[~df['date'].isin(disagreements[disagreements].index)]
    df=df.drop_duplicates('date',keep='last').sort_values('date').set_index('date')
    df.index=pd.to_datetime(df.index)
    return df


def official_treasury_history(factor: str, today:date|None=None) -> pd.DataFrame:
    if factor not in ALLOWED:raise ValueError('UNSUPPORTED_TREASURY_FACTOR')
    today=today or date.today()
    # Include previous calendar year for 20-session lookbacks in early January.
    out=[]
    for year in ((today.year-1,today.year) if today.month in (1,2) else (today.year,)):
        resp=requests.get(BASE_URL,params={'data':'daily_treasury_yield_curve',
                'field_tdr_date_value':str(year)},timeout=(4,9),
                headers={'User-Agent':'AlphaPulse-LocalReadOnly/1.0','Accept':'application/atom+xml,application/xml'})
        if resp.status_code!=200:raise RuntimeError('TREASURY_HTTP_'+str(resp.status_code))
        out.append(parse_treasury_xml(resp.content,factor))
    if not out:return pd.DataFrame(columns=['close'])
    return pd.concat(out).sort_index().loc[lambda df:df.index.date<=today].tail(160)
