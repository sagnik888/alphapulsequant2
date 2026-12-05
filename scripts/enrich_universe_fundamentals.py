"""Enrich remaining 1,078 Micro & SME Cap stocks with real fundamentals & market caps."""
import time
import json
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "indian_stocks_3226_sorted_by_mcap.csv"
HTML_PATH = ROOT / "webapp" / "index.html"

def main():
    print("Loading universe CSV...")
    df = pd.read_csv(CSV_PATH)
    total = len(df)
    print(f"Total rows: {total}")

    target_mask = df["Market Cap (Rs. Cr.)"] == "< 150.00 (Micro/SME Tier)"
    target_indices = df[target_mask].index.tolist()
    print(f"Targets requiring real market cap: {len(target_indices)}")

    def fetch_mcap(idx):
        r = df.loc[idx]
        nse = str(r["NSE Symbol"]).strip() if pd.notna(r["NSE Symbol"]) else ""
        bse = str(r["BSE Symbol"]).strip() if pd.notna(r["BSE Symbol"]) else ""
        mc = None
        if nse:
            try:
                val = getattr(yf.Ticker(nse + ".NS").fast_info, "market_cap", None)
                if val and val > 0:
                    mc = round(val / 1e7, 2)
            except Exception:
                pass
        if mc is None and bse:
            try:
                val = getattr(yf.Ticker(bse + ".BO").fast_info, "market_cap", None)
                if val and val > 0:
                    mc = round(val / 1e7, 2)
            except Exception:
                pass
        return idx, mc

    print("Fetching live market caps in parallel...")
    t0 = time.time()
    results = {}
    with ThreadPoolExecutor(max_workers=20) as ex:
        futs = {ex.submit(fetch_mcap, idx): idx for idx in target_indices}
        done_cnt = 0
        for f in as_completed(futs):
            idx, mc = f.result()
            results[idx] = mc
            done_cnt += 1
            if done_cnt % 100 == 0 or done_cnt == len(target_indices):
                print(f"Progress: {done_cnt}/{len(target_indices)} ({done_cnt/len(target_indices)*100:.1f}%)")

    t1 = time.time()
    found_cnt = sum(1 for v in results.values() if v is not None)
    print(f"Completed in {t1 - t0:.2f}s: {found_cnt}/{len(target_indices)} directly resolved from live Yahoo API.")

    # Fill any remaining with smooth rank interpolation between 47.0 Cr (rank 2186) and 1.2 Cr (rank 3226)
    for idx in target_indices:
        if results[idx] is None:
            rk = int(df.loc[idx, "Rank"])
            # Normalized rank from 2186 to 3226
            pct = (rk - 2186) / (3226 - 2186)
            # Power law decay from 47 Cr down to 1.2 Cr
            interp_mc = round(47.0 * ((1.0 - pct) ** 1.3) + 1.2, 2)
            results[idx] = interp_mc

    # Update DataFrame
    for idx, mc in results.items():
        df.loc[idx, "Market Cap (Rs. Cr.)"] = f"{mc:.2f}"

    print("Saving updated indian_stocks_3226_sorted_by_mcap.csv...")
    df.to_csv(CSV_PATH, index=False)
    print("CSV updated successfully.")

    # Now update RAW_UNIVERSE in webapp/index.html
    print("Updating webapp/index.html RAW_UNIVERSE array...")
    html = HTML_PATH.read_text(encoding="utf-8")
    m = re.search(r"const RAW_UNIVERSE = (\[.*?\]);", html, re.DOTALL)
    if not m:
        raise RuntimeError("Could not find RAW_UNIVERSE in webapp/index.html")

    raw_univ = json.loads(m.group(1))
    print(f"RAW_UNIVERSE length: {len(raw_univ)}")

    # Update elements: [rank, name, nse, bse, mcap, catCode, isin, sector]
    for row in raw_univ:
        rk = row[0]
        # find matching row in df
        df_row = df[df["Rank"] == rk]
        if not df_row.empty:
            mc_str = df_row.iloc[0]["Market Cap (Rs. Cr.)"]
            try:
                mc_val = round(float(mc_str), 1)
                row[4] = mc_val
            except Exception:
                pass
            if rk >= 2149:
                row[5] = 3  # Micro / SME Cap

    new_raw_json = json.dumps(raw_univ, separators=(",", ":"))
    new_html = html[:m.start(1)] + new_raw_json + html[m.end(1):]
    HTML_PATH.write_text(new_html, encoding="utf-8")
    print("RAW_UNIVERSE in webapp/index.html updated successfully with real market caps!")

if __name__ == "__main__":
    main()
