"""Institutional-flow overlays for AlphaPulse Quant v6.0.
Every loader is best-effort: missing data leaves NaN (neutral) and the scorer rescales, so nothing is invented.
Outbound NSE requests are paced by TokenBucketLimiter at 92.5% utilization.
"""
import re, json, datetime as dt, time, io, os, math
from pathlib import Path
import numpy as np
import pandas as pd
from .data import ist_now
from .ratelimit import get_limiter, clamp_utilization

HDR = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
       "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"}
ARCH = "https://nsearchives.nseindia.com"
DELIV_URL = ARCH + "/products/content/sec_bhavdata_full_{d}.csv"
BULK_URL, BLOCK_URL = ARCH + "/content/equities/bulk.csv", ARCH + "/content/equities/block.csv"


def log(*a):
    print("[flows]", *a, flush=True)


# --------------------------------------------------------------------------- delivery %
def load_delivery(cfg, download=True):
    """5-day avg delivery% / ~45-day avg delivery% (>1 = rising conviction buying).
    Holidays/missing days are remembered (.miss) so reruns don't re-hit NSE; a blocked network aborts fast."""
    folder = Path(cfg.cache_dir) / "delivery"
    folder.mkdir(parents=True, exist_ok=True)
    day, have, errs, tries = ist_now().date(), 0, 0, 0
    sess = None
    lim = get_limiter("nse_archives", clamp_utilization(getattr(cfg, "api_utilization", 0.925)))
    while have < cfg.delivery_days and (ist_now().date() - day).days < cfg.delivery_days * 2:
        if day.weekday() < 5:
            f, miss = folder / f"{day:%d%m%Y}.csv", folder / f"{day:%d%m%Y}.miss"
            # A .miss file is only a negative lookup hint, not proof of a
            # trading holiday. Recheck after seven days; never turn a CDN
            # login/anti-bot HTML page into a permanently missing session.
            if miss.exists() and time.time()-miss.stat().st_mtime >= 7*86400:
                miss.unlink(missing_ok=True)
            if not f.exists() and not miss.exists() and download and errs < 3:
                try:
                    import requests
                    sess = sess or requests.Session()
                    lim.acquire()
                    r = sess.get(DELIV_URL.format(d=f"{day:%d%m%Y}"), headers=HDR, timeout=12)
                    tries += 1
                    body = r.content if isinstance(r.content,bytes) else b''
                    # HTTP 200 may itself be an NSE anti-bot/interstitial page.
                    # Only cache actual parseable equity delivery reports.
                    plausible = False
                    if r.status_code == 200 and body:
                        try:
                            preview = pd.read_csv(io.BytesIO(body),nrows=2)
                            cols = [str(c).strip().upper() for c in preview.columns]
                            plausible = ('SYMBOL' in cols and
                                         any('DELIV_PER' in c for c in cols) and
                                         len(preview)>0)
                        except (ValueError,TypeError,pd.errors.ParserError,UnicodeError):
                            pass
                    if plausible:
                        tmp=f.with_suffix('.tmp')
                        tmp.write_bytes(body)
                        tmp.replace(f)
                        errs = 0
                    elif r.status_code in (403, 429):
                        errs += 1
                        lim.penalize_429(attempt=errs)
                    elif r.status_code==404 and (ist_now().date()-day).days>=7:
                        miss.write_text('HTTP_404_RETRY_AFTER_SEVEN_DAYS')
                    else:
                        # A short/HTML 200, early 404 or transient 5xx is NOT
                        # a holiday and must remain retryable on next refresh.
                        errs += 1
                except Exception:
                    errs += 1
            have += f.exists()
        day -= dt.timedelta(days=1)
    if errs >= 3:
        log("delivery: NSE blocked/unreachable - using cached files only")
    frames = []
    for f in sorted(folder.glob("*.csv")):
        try:
            d = pd.read_csv(f, skipinitialspace=True)
            d.columns = [c.strip().upper() for c in d.columns]
            if "SERIES" in d:
                d = d[d["SERIES"].astype(str).str.strip() == "EQ"]
            dc = next(c for c in d.columns if "DELIV_PER" in c)
            d = d[["SYMBOL", dc]].rename(columns={dc: "dp"})
            d["dp"] = pd.to_numeric(d["dp"], errors="coerce")
            d["date"] = f.stem
            frames.append(d)
        except Exception:
            continue
    if not frames:
        return None
    a = pd.concat(frames)
    a["date"] = pd.to_datetime(a["date"], format="%d%m%Y")
    p = a.pivot_table(index="SYMBOL", columns="date", values="dp").sort_index(axis=1)
    if p.shape[1] < 15 or (ist_now().date() - p.columns[-1].date()).days > 14:
        return None
    p = p.iloc[:, -cfg.delivery_days:]
    r = p.iloc[:, -5:].mean(axis=1) / p.mean(axis=1)
    log(f"delivery: {p.shape[1]} days, {len(r)} symbols")
    return pd.DataFrame({"deliv_ratio": r, "deliv5": p.iloc[:, -5:].mean(axis=1)})


# --------------------------------------------------------------------------- bulk / block deals
DII = re.compile(r"(MUTUAL FUND|\bMF\b|LIFE INSURANCE|GENERAL INSURANCE|INSURANCE|PRUDENTIAL|SBI FUNDS|HDFC AMC|"
                 r"NIPPON INDIA MUTUAL|KOTAK MAHINDRA MUTUAL|KOTAK AMC|UTI MUTUAL|UTI AMC|PENSION|EPFO|\bNPS\b|"
                 r"\bAMC\b|ASSET MANAGEMENT|PROVIDENT FUND)")
FOREIGN = re.compile(r"(SINGAPORE|MAURITIUS|LUXEMBOURG|IRELAND|CAYMAN|\bPTE\b|B\.?V\b|GOLDMAN SACHS|MORGAN STANLEY|"
                     r"SOCIETE GENERALE|BNP PARIBAS|CITIGROUP|NOMURA|JPMORGAN|J\.? ?P\.? MORGAN|MERRILL|\bUBS\b|DEUTSCHE|BARCLAYS|"
                     r"ABU DHABI|GOVERNMENT OF|VANGUARD|BLACKROCK|FIDELITY|OVERSEAS|\bFPI\b|FOREIGN PORTFOLIO)")
PROP = re.compile(r"(JANE STREET|GRAVITON|NK SECURITIES|QUADEYE|TOWER RESEARCH|OPTIVER|IMC TRADING|HUDSON RIVER|"
                  r"CITADEL SEC|JUMP TRADING|\bARBITRAGE\b|ALGO|PROPRIETARY|MARKET MAKER|\bHRT\b|WOLVERINE|"
                  r"BOFA SECURITIES|RELIGARE|ZERODHA|KOTAK SECURITIES|HDFC SECURITIES|ICICI SECURITIES|AXIS SECURITIES|"
                  r"SBI CAP SECURITIES|MOTILAL OSWAL FINANCIAL|ANGEL ONE|UPSTOX|SHAREKHAN|\bBROKING\b|\bBROKERAGE\b|"
                  r"\bSECURITIES\b)")
CORP = re.compile(r"(\bLTD\b|LIMITED|\bLLP\b|\bPVT\b|FUND|TRUST|BANK|SECURITIES|CAPITAL|INVEST|FINANCE|HOLDINGS|"
                  r"\bINC\b|CORP|\bLLC\b|PARTNERS|FINANCIAL|BROKING|ENTERPRISES|INDUSTRIES|TRADING)")


def classify_client(name):
    n = str(name or "").strip().upper()
    if not n:
        return "unknown_institution"
    if DII.search(n):
        return "dii"
    if FOREIGN.search(n):
        return "foreign"
    if PROP.search(n):
        return "prop"
    if CORP.search(n):
        return "unknown_institution"
    return "hni"


def _col(df, *keys):
    for c in df.columns:
        if all(k in c.lower() for k in keys):
            return c
    return None


def _validate_official_deal_csv(content: bytes) -> tuple[str,int]:
    """Reject HTML, truncated, header-only or non-NSE files before persisting.

    NSE daily bulk/block CSV may legitimately contain no records. Empty data is
    an explicit EMPTY_REPORT, never a successfully refreshed deal observation.
    """
    if not isinstance(content,bytes) or not 50 <= len(content) <= 8_000_000:
        return ('INVALID_SIZE',0)
    decoded=content.decode('utf-8-sig',errors='replace')
    if decoded.lstrip().lower().startswith(('<html','<!doctype','{','[')):
        return ('INVALID_FORMAT',0)
    try:
        df=pd.read_csv(io.StringIO(decoded),dtype=str)
        df.columns=[str(c).strip() for c in df.columns]
        sym=_col(df,'symbol');client=_col(df,'client')
        side=_col(df,'buy');qty=_col(df,'quant') or _col(df,'qty')
        price=_col(df,'price');day=_col(df,'date')
        if not all((sym,client,side,qty,price,day)):
            return ('INVALID_SCHEMA',0)
        if df.empty:
            return ('EMPTY_REPORT',0)
        d=df[day].astype(str).str.strip()
        dated=pd.to_datetime(d,format='%d-%b-%Y',errors='coerce')
        dated=dated.fillna(pd.to_datetime(d,format='%d/%m/%Y',errors='coerce'))
        dated=dated.fillna(pd.to_datetime(d,format='%Y-%m-%d',errors='coerce'))
        sides=df[side].astype(str).str.strip().str.upper().isin(('BUY','SELL','B','S'))
        q=pd.to_numeric(df[qty].astype(str).str.replace(',',''),errors='coerce')
        px=pd.to_numeric(df[price].astype(str).str.replace(',',''),errors='coerce')
        valid=(dated.notna() & (dated<=pd.Timestamp(ist_now().date())) &
               (dated>=pd.Timestamp(ist_now().date()-dt.timedelta(days=45))) &
               sides & q.gt(0) & px.gt(0) & np.isfinite(q) & np.isfinite(px) &
               df[sym].astype(str).str.fullmatch(r'[A-Za-z0-9&._\-]{2,35}').fillna(False))
        count=int(valid.sum())
        return ('VALID_DISCLOSURE' if count else 'NO_VALID_RECENT_ROWS',count)
    except (ValueError,TypeError,pd.errors.ParserError):
        return ('INVALID_CSV',0)


def download_deals(cfg):
    """Retrieve verified NSE bulk/block CSV, with an independent fallback.

    A 403/429/5xx from the daily archive is NOT grounds to skip the separate
    NSE historicalOR endpoint. Neither source may overwrite a valid cache with
    an HTML challenge, a header-only CSV, or an expired/non-NSE record.
    """
    out=Path(cfg.deals_dir);out.mkdir(parents=True,exist_ok=True)
    accepted=0;outcomes=[];empties=0
    lim=get_limiter('nse_archives',clamp_utilization(getattr(cfg,'api_utilization',0.925)))
    import requests
    session=requests.Session();session.headers.update(HDR)
    for kind,url in (('bulk',BULK_URL),('block',BLOCK_URL)):
        status='SOURCE_UNAVAILABLE'
        rows=0
        source_body=None
        # The two NSE endpoints are independent: always try the historical
        # one when the daily URL fails for *any* reason, including HTTP errors.
        try:
            lim.acquire()
            r=session.get(url,timeout=12)
            if r.status_code==200:
                status,rows=_validate_official_deal_csv(r.content)
                outcomes.append(f'{kind}:daily_{status}:{rows}')
                if status=='VALID_DISCLOSURE':source_body=r.content
            else:
                outcomes.append(f'{kind}:daily_HTTP_{r.status_code}')
        except Exception as exc:
            outcomes.append(f'{kind}:daily_{type(exc).__name__}')
        if source_body is None:
            from urllib.parse import urlencode
            d1=ist_now().date();d0=d1-dt.timedelta(days=6)
            params={'optionType':kind+'_deals','from':d0.strftime('%d-%m-%Y'),
                    'to':d1.strftime('%d-%m-%Y'),'csv':'true'}
            archive='https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?'+urlencode(params)
            try:
                lim.acquire();session.get('https://www.nseindia.com',timeout=9)
                lim.acquire();alt=session.get(archive,timeout=12)
                if alt.status_code==200:
                    alt_status,alt_rows=_validate_official_deal_csv(alt.content)
                    outcomes.append(f'{kind}:historical_{alt_status}:{alt_rows}')
                    if alt_status=='VALID_DISCLOSURE':
                        status,rows,source_body=alt_status,alt_rows,alt.content
                    elif status=='EMPTY_REPORT' and alt_status=='EMPTY_REPORT':
                        empties+=1
                else:
                    outcomes.append(f'{kind}:historical_HTTP_{alt.status_code}')
            except Exception as exc:
                outcomes.append(f'{kind}:historical_{type(exc).__name__}')
        if source_body is None:
            continue
        try:
            dest=out/f'auto_{kind}_{ist_now().date():%Y%m%d}.csv'
            tmp=dest.with_suffix('.tmp');tmp.write_bytes(source_body);tmp.replace(dest)
            accepted+=1
        except OSError as exc:
            outcomes.append(f'{kind}:cache_{type(exc).__name__}')
    status='SUCCESS' if accepted==2 else 'PARTIAL' if accepted else ('EMPTY_REPORT' if empties==2 else 'UNAVAILABLE')
    _record_flow_attempt(cfg,'deals',status,detail=';'.join(outcomes),rows=accepted)
    log(f'deals: {accepted}/2 verified NSE files; status={status}')
    return accepted


def load_deals(cfg, window=20, allow_historical=False):
    """Net bulk+block buying in Rs crore over the last `window` deal-days, by client type (prop excluded)."""
    ddir = Path(cfg.deals_dir)
    files = list(ddir.glob("*.csv"))
    for fixed_name in ("pasted_deals.csv", "uploaded_deals.csv", "deals.csv"):
        fp = ddir / fixed_name
        if fp.exists() and fp not in files:
            files.append(fp)
    if not files:
        return None
    parts = []
    for f in files:
        try:
            d = pd.read_csv(f, skipinitialspace=True)
            d.columns = [str(c).strip() for c in d.columns]
            sym, cli, side = _col(d, "symbol"), _col(d, "client"), _col(d, "buy")
            qty, px, dc = _col(d, "quant") or _col(d, "qty"), _col(d, "price"), _col(d, "date")
            if not all([sym, cli, side, qty, px, dc]):
                continue
            x = pd.DataFrame({
                "sym": d[sym].astype(str).str.strip(), "client": d[cli],
                "sign": d[side].astype(str).str.upper().str.startswith("B").map({True: 1, False: -1}),
                "val": pd.to_numeric(d[qty].astype(str).str.replace(",", ""), errors="coerce")
                       * pd.to_numeric(d[px].astype(str).str.replace(",", ""), errors="coerce") / 1e7,
                "date": pd.to_datetime(d[dc].astype(str).str.strip(), format="%d-%b-%Y", errors="coerce")
                        .fillna(pd.to_datetime(d[dc].astype(str).str.strip(), format="%d/%m/%Y", errors="coerce"))
                        .fillna(pd.to_datetime(d[dc].astype(str).str.strip(), format="%Y-%m-%d", errors="coerce"))})
            # Reject ambiguous side, non-positive quantity/price, future dates and
            # records with blank symbol; no malformed record becomes a SELL by default.
            side_clean=d[side].astype(str).str.upper().str.strip()
            valid_side=side_clean.isin(['BUY','SELL','B','S'])
            qty_raw=pd.to_numeric(d[qty].astype(str).str.replace(',',''),errors='coerce')
            price_raw=pd.to_numeric(d[px].astype(str).str.replace(',',''),errors='coerce')
            valid=(valid_side & (qty_raw>0) & (price_raw>0) &
                   x['date'].notna() & (x['date']<=pd.Timestamp(ist_now().date())) &
                   x['sym'].str.fullmatch(r'[A-Za-z0-9&._\-]{2,35}').fillna(False))
            parts.append(x.loc[valid].dropna())
        except Exception:
            continue
    if not parts:
        return None
    a = pd.concat(parts).drop_duplicates()
    # A file with header-only or entirely rejected records is not a valid deal
    # feed. Previously this crashed at dates[-1] and blanked the Flows endpoint.
    if a.empty:
        return None
    dates = sorted(a["date"].unique())
    if not allow_historical and (pd.Timestamp(ist_now().date()) - pd.Timestamp(dates[-1])).days > 45:
        return None
    cut = dates[-window:][0]
    a = a[a["date"] >= cut].copy()
    a["type"] = a["client"].map(classify_client)
    a["net"] = a["sign"] * a["val"]
    p = a.pivot_table(index="sym", columns="type", values="net", aggfunc="sum", fill_value=0.0)
    for c in ("foreign", "dii", "hni", "prop", "other"):
        if c not in p:
            p[c] = 0.0
    out = pd.DataFrame({"deal_foreign_cr": p["foreign"], "deal_dii_cr": p["dii"], "deal_hni_cr": p["hni"],
                        "deal_other_cr": p["other"], "deal_prop_cr": p["prop"]})
    out["deal_net_cr"] = out["deal_foreign_cr"] + out["deal_dii_cr"] + out["deal_hni_cr"]   # conviction net
    out["deal_n"] = a.groupby("sym").size()
    out.attrs["last_day"] = str(pd.Timestamp(a["date"].max()).date())
    out.attrs["disclosure_rows"] = int(len(a))
    log(f"deals: {len(a)} rows, {len(out)} symbols, {a['date'].nunique()} deal-days")
    return out


# --------------------------------------------------------------------------- FPI quarterly holding
def load_fpi(cfg):
    f = Path(cfg.fpi_csv)
    if not f.exists():
        return None
    d = pd.read_csv(f)
    d.columns = [c.strip().lower() for c in d.columns]
    if not {"symbol", "quarter", "fpi_pct"} <= set(d.columns):
        return None
    d["quarter"] = pd.to_datetime(d["quarter"], errors="coerce")
    # A quarter-end is NOT the publication timestamp. Require an explicitly
    # supplied source publication date before allowing a confirmed label.
    if "published_at" in d.columns:
        d["published_at"] = pd.to_datetime(d["published_at"], errors="coerce")
        d = d[d["published_at"].notna() & (d["published_at"] <= pd.Timestamp(ist_now().date()))]
        d["fpi_available_verified"] = 1.0
    else:
        d["fpi_available_verified"] = 0.0
    d["fpi_pct"] = pd.to_numeric(d["fpi_pct"], errors="coerce")
    d = d.dropna(subset=["quarter", "fpi_pct"]).sort_values(["symbol", "quarter"])
    if d.empty or (pd.Timestamp(ist_now().date()) - d["quarter"].max()).days > 400:
        return None
    rows = {}
    for s, g in d.groupby("symbol"):
        v = g["fpi_pct"].to_numpy(dtype=float)
        if len(v) < 2:
            continue
        diffs = np.diff(v)
        streak = 0
        for x in diffs[::-1]:
            if x > 0:
                streak += 1
            else:
                break
        rows[s] = {"fpi_qoq": diffs[-1], "fpi_streak": streak, "fpi_pct": v[-1],
                   "fpi_chg_total": v[-1] - v[0],
                   "fpi_available_verified": float(g["fpi_available_verified"].iloc[-1])}
    log(f"fpi: {len(rows)} symbols")
    return pd.DataFrame(rows).T.astype(float) if rows else None


# Source diagnostics are separate from official observations; no guessed values.
def _flow_diagnostics_path(cfg, kind):
    return Path(cfg.cache_dir) / f"{kind}_refresh_diagnostics.json"


def _record_flow_attempt(cfg, kind, status, *, detail=None, rows=0):
    path=_flow_diagnostics_path(cfg,kind)
    record={'last_attempt_utc':dt.datetime.now(dt.timezone.utc).isoformat(),
            'status':status,'rows_accepted':int(rows)}
    if detail is not None: record['detail']=str(detail)[:160]
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix('.tmp')
        tmp.write_text(json.dumps(record),encoding='utf-8')
        tmp.replace(path)
    except (OSError,ValueError,TypeError): pass
    return record


def _flow_attempt_status(cfg,kind):
    try:
        obj=json.loads(_flow_diagnostics_path(cfg,kind).read_text(encoding='utf-8'))
        return obj if isinstance(obj,dict) else {'status':'INVALID_DIAGNOSTIC'}
    except (OSError,ValueError,TypeError):
        return {'status':'NOT_ATTEMPTED'}


# v7.2.13: authenticated, read-only NSE cash activity from Upstox analytics.
# Official API contract: GET /v2/market/{fii,dii}, data_type=NSE_EQ|CASH,
# interval=1D; buy_amount/sell_amount are INR, not crores.
# Uses only environment-provided credentials; never exposes bearer tokens.
def _upstox_cash_flow_observations(cfg):
    # Both supported read-only token sources can be configured. Prefer the
    # longer-lived analytics token; if it is rejected for authorization, try
    # the independently configured daily access token *once* per category.
    # Never try alternative credentials for rate limits or provider outages.
    tokens=list(dict.fromkeys(x for x in (
        os.environ.get('UPSTOX_ANALYTICS_TOKEN','').strip(),
        os.environ.get('UPSTOX_ACCESS_TOKEN','').strip()) if x))
    if not tokens:
        for category in ('fii','dii'):
            _record_flow_attempt(cfg,'upstox_'+category,'NO_AUTHENTICATED_TOKEN')
        return {}
    import requests
    result={}
    now=ist_now().date()
    for category in ('fii','dii'):
        try:
            url='https://api.upstox.com/v2/market/'+category
            auth_failures=0
            for token in tokens:
                r=requests.get(url,
                    params={'data_type':'NSE_EQ|CASH','interval':'1D'},
                    headers={'Accept':'application/json','Authorization':'Bearer '+token},
                    timeout=(4,12))
                if r.status_code in (401,403):
                    auth_failures+=1
                    continue
                break
            if r.status_code!=200:
                status='AUTH_REJECTED' if r.status_code in (401,403) else 'HTTP_ERROR'
                _record_flow_attempt(cfg,'upstox_'+category,status,
                                     detail='HTTP_'+str(r.status_code),rows=0)
                continue
            payload=r.json()
            if not isinstance(payload,dict) or payload.get('status')!='success':
                raise ValueError('UPSTOX_INVALID_RESPONSE_ENVELOPE')
            data=payload.get('data')
            # Upstox SDK examples document BOTH a list of activity rows and
            # an object keyed by segment. Reject non-cash rows in either form.
            if isinstance(data,dict):
                rows=data.get('NSE_EQ|CASH')
                if isinstance(rows,dict):rows=[rows]
            elif isinstance(data,list):
                rows=[row for row in data if isinstance(row,dict) and
                      row.get('segment','NSE_EQ|CASH')=='NSE_EQ|CASH']
            else:
                rows=None
            if not isinstance(rows,list):
                raise ValueError('UPSTOX_CASH_SEGMENT_MISSING')
            accepted=0
            seen_day_values={}
            conflicting_days=set()
            for row in rows:
                if not isinstance(row,dict) or row.get('segment','NSE_EQ|CASH')!='NSE_EQ|CASH':continue
                try:
                    raw_time=int(row['time_stamp'])
                    # API specifies milliseconds, never reinterpret seconds.
                    if raw_time<1_500_000_000_000 or raw_time>4_100_000_000_000:continue
                    stamp=pd.Timestamp(raw_time,unit='ms',tz='UTC').tz_convert('Asia/Kolkata')
                    day=stamp.date()
                    buy=float(row['buy_amount']);sell=float(row['sell_amount'])
                    if not (math.isfinite(buy) and math.isfinite(sell)
                            and 0<=buy<1e14 and 0<=sell<1e14):continue
                    if day>now or (now-day).days>45:continue
                    key=day.isoformat()
                    amt=round((buy-sell)/1e7,4)  # rupees => Rs crore
                    if key in seen_day_values and seen_day_values[key] != (buy,sell):
                        conflicting_days.add(key)
                        continue
                    seen_day_values[key]=(buy,sell)
                except (KeyError,ValueError,TypeError,OverflowError):continue
            for key in conflicting_days:
                seen_day_values.pop(key,None)
            for key,(buy,sell) in seen_day_values.items():
                result.setdefault(key,{})[category]=round((buy-sell)/1e7,4)
                accepted+=1
            _record_flow_attempt(cfg,'upstox_'+category,
                'DUPLICATE_CONFLICT' if conflicting_days else 'SUCCESS' if accepted else 'NO_VALID_DATED_RECORDS',
                rows=accepted,detail=f'{len(conflicting_days)} conflicting daily observations withheld' if conflicting_days else None)
        except Exception as exc:
            _record_flow_attempt(cfg,'upstox_'+category,'PROVIDER_ERROR',detail=type(exc).__name__)
    return result


# --------------------------------------------------------------------------- market-level FII / DII
def market_flows(cfg, download=True):
    """Read dated FII/DII cash-market amounts; preserve incomplete days as missing.

    Download failures are recorded independently rather than claiming cached data
    is current. Rejected/future/invalid exchange rows are never persisted.
    """
    f=Path(cfg.cache_dir)/'fii_dii.json'
    try:
        stored=json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}
        hist=stored if isinstance(stored,dict) else {}
    except (OSError,ValueError,TypeError):
        hist={}
    if download:
        # Prefer broker-reported NSE cash transactions when authenticated.
        # Only fill missing series/days from NSE's provisional source.
        broker_hist=_upstox_cash_flow_observations(cfg)
        added=0
        for day,values in broker_hist.items():
            for category,amount in values.items():
                hist.setdefault(day,{})[category]=amount
                hist[day].setdefault('_sources',{})[category]='UPSTOX_NSE_EQ_CASH_INR_CONVERTED_CRORE'
                added+=1
        # NSE fallback only when Upstox has not supplied both sides for at
        # least five distinct recent sessions. Avoid redundant NSE traffic and
        # rate-limit/anti-bot blocking when authenticated broker data suffices.
        paired=sorted((day for day,rec in broker_hist.items()
                       if rec.get('fii') is not None and rec.get('dii') is not None))
        adequate=bool(len(paired)>=5 and
                      (ist_now().date()-dt.date.fromisoformat(paired[-1])).days<=5)
        if adequate:
            _record_flow_attempt(cfg,'fii_dii','SKIPPED_BROKER_COMPLETE',rows=len(paired))
        if not adequate:
          try:
            import requests
            lim=get_limiter('nse_archives',clamp_utilization(getattr(cfg,'api_utilization',0.925)))
            sess=requests.Session();sess.headers.update({**HDR,'Referer':'https://www.nseindia.com/reports/fii-dii'})
            lim.acquire();sess.get('https://www.nseindia.com',timeout=12)
            lim.acquire();sess.get('https://www.nseindia.com/reports/fii-dii',timeout=9)
            lim.acquire();r=sess.get('https://www.nseindia.com/api/fiidiiTradeReact',timeout=12)
            if r.status_code!=200:
                _record_flow_attempt(cfg,'fii_dii','HTTP_ERROR',detail=f'HTTP {r.status_code}')
            else:
                payload=r.json()
                if isinstance(payload,dict):
                    payload=payload.get('data') or payload.get('records') or []
                if not isinstance(payload,list):
                    raise ValueError('NSE flow response is not a list')
                accepted=0
                now_day=ist_now().date()
                # NSE sometimes returns duplicate category/date rows. An
                # exact repetition is harmless; contradictory values must not
                # be resolved by whichever happens to appear last in JSON.
                day_values={}
                conflicts=set()
                for row in payload:
                    if not isinstance(row,dict):continue
                    cat=str(row.get('category','')).upper()
                    k='fii' if ('FII' in cat or 'FPI' in cat) else 'dii' if 'DII' in cat else None
                    if not k:continue
                    day=pd.to_datetime(row.get('date'),dayfirst=True,errors='coerce')
                    amount=pd.to_numeric(str(row.get('netValue','')).replace(',',''),errors='coerce')
                    if pd.isna(day) or pd.isna(amount) or not np.isfinite(float(amount)):continue
                    if day.date()>now_day or (now_day-day.date()).days>45:continue
                    key=(day.strftime('%Y-%m-%d'),k)
                    value=float(amount)
                    if key in day_values and abs(day_values[key]-value)>1e-6:
                        conflicts.add(key)
                    else:
                        day_values[key]=value
                for (day,k),value in day_values.items():
                    row_cache=hist.setdefault(day,{})
                    if row_cache.get('_sources',{}).get(k)=='UPSTOX_NSE_EQ_CASH_INR_CONVERTED_CRORE':
                        continue  # broker observation overrides NSE provisional
                    if (day,k) in conflicts:
                        # Reject the conflicting field, including a previously
                        # saved provisional value for the same date/category.
                        row_cache.pop(k,None)
                        if '_sources' in row_cache:row_cache['_sources'].pop(k,None)
                        continue
                    row_cache[k]=value
                    row_cache.setdefault('_sources',{})[k]='NSE_PROVISIONAL_CASH_API_CRORE'
                    accepted+=1
                _record_flow_attempt(cfg,'fii_dii',
                    'DUPLICATE_CONFLICT' if conflicts else 'SUCCESS' if accepted else 'NO_VALID_DATED_RECORDS',
                    rows=accepted,detail=f'{len(conflicts)} conflicting NSE daily/category records rejected' if conflicts else None)
          except Exception as exc:
            _record_flow_attempt(cfg,'fii_dii','PROVIDER_ERROR',detail=type(exc).__name__)
            log('market FII/DII fetch failed:',type(exc).__name__)
        if added or _flow_attempt_status(cfg,'fii_dii').get('status') in ('SUCCESS','DUPLICATE_CONFLICT'):
            try:
                f.parent.mkdir(parents=True,exist_ok=True)
                tmp=f.with_suffix('.tmp')
                tmp.write_text(json.dumps(hist,sort_keys=True,allow_nan=False),encoding='utf-8')
                tmp.replace(f)
            except (OSError,ValueError,TypeError):pass
    if not hist:return None
    valid_days=[]
    for day,amounts in hist.items():
        try:
            date=dt.date.fromisoformat(day)
            if date>ist_now().date() or not isinstance(amounts,dict):continue
            valid_days.append(day)
        except (ValueError,TypeError):continue
    days=sorted(valid_days)[-20:]
    if not days or (ist_now().date()-dt.date.fromisoformat(days[-1])).days>14:return None
    def _net(day,category):
        try:
            value=float(hist[day].get(category))
            return value if np.isfinite(value) else None
        except (TypeError,ValueError,OverflowError):return None
    fii=[_net(d,'fii') for d in days]
    dii=[_net(d,'dii') for d in days]
    def complete(series,n):
        tail=series[-n:]
        return round(float(sum(tail)),3) if len(tail)==n and all(x is not None for x in tail) else None
    def qualified_complete(series,n):
        # Source tags alone do not establish a continuous 5/20-session window.
        # Suppress aggregates with old and sparse sessions or missing recent
        # exchange days; keep individual valid dated observations visible.
        if len(days)<n:return None
        window=days[-n:]
        newest=dt.date.fromisoformat(window[-1])
        oldest=dt.date.fromisoformat(window[0])
        age=(ist_now().date()-newest).days
        limit=12 if n==5 else 42
        if age>5 or (newest-oldest).days>limit:
            return None
        return complete(series,n)
    # A mathematical sum of operator/legacy cache entries is not an exchange-
    # qualified FII/DII trend. Provide separate qualified 5/20-session fields;
    # the historical aggregate is retained only for compatibility and is tagged.
    trusted={'UPSTOX_NSE_EQ_CASH_INR_CONVERTED_CRORE', 'NSE_PROVISIONAL_CASH_API_CRORE'}
    def _verified(day,category):
        record=hist[day]
        source=record.get('_sources',{}).get(category) if isinstance(record.get('_sources'),dict) else None
        return _net(day,category) if source in trusted else None
    verified_fii=[_verified(d,'fii') for d in days]
    verified_dii=[_verified(d,'dii') for d in days]
    verified_latest={k:next((d for d in reversed(days) if _verified(d,k) is not None),None)
                     for k in ('fii','dii')}
    verified_latest_values={k:_verified(verified_latest[k],k) if verified_latest[k] else None
                            for k in ('fii','dii')}
    latest={k:next((day for day in reversed(days) if _net(day,k) is not None),None) for k in ('fii','dii')}
    latest_values={k:_net(latest[k],k) if latest[k] else None for k in ('fii','dii')}
    for k in latest:
        if latest[k] and (ist_now().date()-dt.date.fromisoformat(latest[k])).days>14:
            latest_values[k]=None
    out_dict = {'last_day':days[-1], 'fii_last':latest_values['fii'], 'dii_last':latest_values['dii'],
            'fii_last_day':latest['fii'], 'dii_last_day':latest['dii'],
            'verified_fii_last':verified_latest_values['fii'],
            'verified_dii_last':verified_latest_values['dii'],
            'verified_fii_last_day':verified_latest['fii'],
            'verified_dii_last_day':verified_latest['dii'],
            'fii_5d':complete(fii,5),'dii_5d':complete(dii,5),
            'fii_20d':complete(fii,20),'dii_20d':complete(dii,20),
            'verified_fii_5d':qualified_complete(verified_fii,5),
            'verified_dii_5d':qualified_complete(verified_dii,5),
            'verified_fii_20d':qualified_complete(verified_fii,20),
            'verified_dii_20d':qualified_complete(verified_dii,20),
            'rollup_source_quality':'VERIFIED_ALL_SESSIONS' if (
                qualified_complete(verified_fii,5) is not None and qualified_complete(verified_dii,5) is not None
            ) else 'MISSING_OR_UNVERIFIED_SESSIONS',
            'days':len(days),
            'series':[{'d':d,'fii':a,'dii':b} for d,a,b in zip(days,fii,dii)],
            'sources':{k:hist[latest[k]].get('_sources',{}).get(k,'LEGACY_CACHE_SOURCE_UNVERIFIED') if latest[k] else None for k in ('fii','dii')},
            'coverage':{'fii_sessions':sum(v is not None for v in fii),
                        'dii_sessions':sum(v is not None for v in dii)}}
    try:
        from .options_flows import get_options_flow_data
        opt_data = get_options_flow_data(cfg)
        out_dict['options_flow'] = opt_data
        out_dict['nifty_pcr'] = opt_data.get('nifty_pcr_oi')
        out_dict['options_sentiment'] = opt_data.get('sentiment')
    except Exception:
        pass
    return out_dict


# --------------------------------------------------------------------------- tags
def big_flag(net_cr, turnover_cr, cfg):
    if net_cr is None or pd.isna(net_cr):
        return ""
    big = lambda x: x >= cfg.big_deal_cr or (x >= 2.0 and x >= cfg.big_deal_turnover_x * max(turnover_cr or 0, 0.1))
    if net_cr > 0 and big(net_cr): return "BIG BUY"
    if net_cr < 0 and big(-net_cr): return "BIG SELL"
    return ""


def flow_tags(r, cfg):
    """Per-stock flow story. Returns list[str]. Inference tags are marked '(inferred)'."""
    g = lambda k, d=np.nan: (d if r.get(k) is None or pd.isna(r.get(k)) else float(r.get(k)))
    tags = []
    bf = big_flag(g("deal_net_cr"), g("turnover_cr", 0), cfg)
    if bf:
        who = max((("foreign", g("deal_foreign_cr", 0)), ("dii", g("deal_dii_cr", 0)), ("hni", g("deal_hni_cr", 0))),
                  key=lambda t: abs(t[1]))
        tags.append(f"DISCLOSED BULK/BLOCK {bf} ({who[0].upper()} participant type INFERRED; Rs{abs(who[1]):.0f}cr)")
    streak, q = g("fpi_streak", 0), g("fpi_qoq")
    near_hi = g("from_high", -1) >= -0.15
    pv_acc = g("cmf20", 0) > 0.08 and g("updown50", 1) > 1.2 and (g("acc_days", 0) - g("dist_days", 0)) >= 1
    dr = g("deliv_ratio")
    fpi_ver = g("fpi_available_verified", 1) > 0
    if streak >= 2 and q > 0 and pv_acc and not pd.isna(dr) and dr >= 1.25 and fpi_ver:
        tags.append(f"FPI SLOW ACCUMULATION (CONFIRMED: FPI SLOW ACCUMULATION CONFIRMED {int(streak)} published Q, price-volume and EOD delivery x{float(dr):.2f})")
    elif streak >= 2 and q > 0 and pv_acc:
        tags.append(f"FPI_HOLDING_RISE_PV_UNCONFIRMED_DELIVERY (FPI holding rising {int(streak)}Q, UNCONFIRMED: publication/delivery/price-volume gate)")
    elif streak >= 2 and q > 0:
        tags.append(f"FPI holding rising {int(streak)}Q (UNCONFIRMED: publication/delivery/price-volume gate)")
    elif pv_acc and g("obv_slope", 0) > 0.03 and (pd.isna(dr) or dr >= 1.0) and g("atr_pct", 9) <= 4.5:
        tags.append("QUIET ACCUMULATION (inferred from price/volume" + (", delivery rising)" if dr >= 1.0 else ")"))
    if g("fpi_qoq", 0) < 0 and q <= -0.5:
        tags.append(f"FPI cutting ({q:+.1f}pp QoQ)")
    dist = g("cmf20", 0) < -0.08 and g("updown50", 1) < 0.85 and (g("dist_days", 0) - g("acc_days", 0)) >= 2
    if dist:
        tags.append("DISTRIBUTION" + (" at highs" if near_hi else "") + " (inferred from price/volume)")
    if not pd.isna(dr) and dr >= 1.25 and g("cmf20", 0) > 0:
        tags.append(f"delivery surge x{dr:.2f}")
    return tags


def load_flows(cfg, download=True):
    if download:
        try:
            download_deals(cfg)
        except Exception as e:
            log("deals download failed:", type(e).__name__)
    parts, avail = [], {}
    for name, fn in (("delivery", lambda: load_delivery(cfg, download)),
                     ("deals", lambda: load_deals(cfg)), ("fpi", lambda: load_fpi(cfg))):
        try:
            r = fn()
        except Exception as e:
            log(name, "failed:", type(e).__name__)
            r = None
        avail[name] = r is not None
        if r is not None:
            parts.append(r)
    return (pd.concat(parts, axis=1) if parts else pd.DataFrame()), avail


# v7.2.9: independent, read-only flow visibility (does not require a stock scan).
def flows_snapshot(cfg, *, refresh: bool = False) -> dict:
    """Display authentic cached NSE disclosures without promoting missing/old data to live.

    Only an explicit operator refresh makes outbound NSE requests. Client labels
    are inference from names, NOT independently certified FII/DII ownership.
    """
    if refresh:
        download_deals(cfg)
    market = market_flows(cfg, download=refresh)
    deals = load_deals(cfg)
    fpi = load_fpi(cfg)
    market_cache = Path(cfg.cache_dir) / "fii_dii.json"
    cached_day = None
    try:
        raw = json.loads(market_cache.read_text(encoding="utf-8"))
        days = []
        for x in raw:
            try:
                if dt.date.fromisoformat(x) <= ist_now().date():
                    days.append(x)
            except (TypeError, ValueError):
                continue
        cached_day = max(days) if days else None
    except (OSError, ValueError, TypeError):
        pass
    market_age = (ist_now().date() - dt.date.fromisoformat(cached_day)).days if cached_day else None
    # A stale/partial cache is useful as provenance, not a source of current amounts.
    paired=bool(market and market.get('fii_last') is not None and market.get('dii_last') is not None
                and market.get('fii_last_day') == market.get('dii_last_day'))
    age_fii=None;age_dii=None
    if market:
        for k in ('fii','dii'):
            try:
                date=dt.date.fromisoformat(str(market.get(k+'_last_day')))
                age=(ist_now().date()-date).days
                if k=='fii':age_fii=age
                else:age_dii=age
            except (TypeError,ValueError):pass
    trusted_sources={'UPSTOX_NSE_EQ_CASH_INR_CONVERTED_CRORE','NSE_PROVISIONAL_CASH_API_CRORE'}
    source_verified=bool(paired and all(market.get('sources',{}).get(k) in trusted_sources for k in ('fii','dii')))
    current_signal_ready=bool(paired and source_verified and age_fii is not None and 0<=age_fii<=5
                              and age_dii is not None and 0<=age_dii<=5)
    market_state = ('MISSING' if cached_day is None else 'STALE' if market is None else
                    'PARTIAL' if not paired else
                    'DELAYED_OLD_OBSERVATION' if not current_signal_ready and age_fii is not None and age_fii>5 else
                    'UNVERIFIED_CACHE_SOURCE' if not source_verified else 'AVAILABLE_DELAYED')
    deal_rows = []
    if deals is not None:
        for symbol, row in deals.iterrows():
            def num(col):
                val = row.get(col)
                return round(float(val), 4) if pd.notna(val) and np.isfinite(float(val)) else None
            deal_rows.append({"symbol": str(symbol),
                "deal_foreign_cr": num("deal_foreign_cr"), "deal_dii_cr": num("deal_dii_cr"),
                "deal_hni_cr": num("deal_hni_cr"), "deal_prop_cr": num("deal_prop_cr"),
                "deal_other_cr": num("deal_other_cr"), "deal_net_cr": num("deal_net_cr"),
                "deal_n": int(row.get("deal_n") or 0),
                "classification": "INFERRED_FROM_DISCLOSED_CLIENT_NAME"})
        deal_rows.sort(key=lambda r: abs(r.get('deal_net_cr') or 0), reverse=True)
    deal_asof = deals.attrs.get('last_day') if deals is not None else None
    deal_age=(ist_now().date()-dt.date.fromisoformat(deal_asof)).days if deal_asof else None
    return {"ok": True, "market_status": market_state, "market": market,
        "market_source_verified":source_verified,
        "market_ready_for_current_signal":current_signal_ready,
        "fii_age_calendar_days":age_fii,"dii_age_calendar_days":age_dii,
        "market_last_cached_day": cached_day, "market_age_calendar_days": market_age,
        "deals_status": "AVAILABLE_DISCLOSURE_NOT_LIVE" if deal_rows else "NO_RECENT_DEALS",
        "deals_asof": deal_asof, "deals_age_calendar_days":deal_age,
        "deals_source_certainty":"EXCHANGE_REPORT_OR_OPERATOR_CSV_NOT_CRYPTOGRAPHICALLY_AUTHENTICATED",
        "deal_symbols": len(deal_rows),
        "deals": deal_rows[:250],
        "fpi_status": "DATED_IMPORT_AVAILABLE" if fpi is not None else "NO_QUALIFIED_FPI_IMPORT",
        "fpi_symbols": int(len(fpi)) if fpi is not None else 0,
        "refresh_diagnostics": {"market":_flow_attempt_status(cfg,'fii_dii'),
                                "upstox_fii":_flow_attempt_status(cfg,'upstox_fii'),
                                "upstox_dii":_flow_attempt_status(cfg,'upstox_dii'),
                                "deals":_flow_attempt_status(cfg,'deals')},
        "sources": {"market": "UPSTOX_AUTHENTICATED_NSE_CASH_OR_NSE_PROVISIONAL_CACHE", "deals": "NSE_BULK_BLOCK_CSV_OR_OPERATOR_IMPORT",
                    "fpi": "OPERATOR_IMPORT_PUBLICATION_DATE_REQUIRED"},
        "limitations": "Institution type is inferred from disclosed client names; no verified beneficial ownership. "
                       "No cached or unavailable values are substituted as current prices/flows. "
                       "A fresh NSE fetch requires official endpoint availability and network access."}
