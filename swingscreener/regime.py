import pandas as pd


def bench_state(b):
    """Benchmark trend state from the index alone."""
    c = b.close
    s50, s200 = c.rolling(50).mean(), c.rolling(200).mean()
    return pd.DataFrame({"above200": c > s200, "trend": s50 > s200, "above50": c > s50})


def market_regime(bench, breadth50, breadth200, vix=None):
    if bench is None or len(bench) < 200 or bench.close.rolling(200).mean().isna().iloc[-1]:
        return {"label": "UNKNOWN", "status": "DATA_INCOMPLETE_NO_BENCHMARK", "points": None,
                "breadth50": round(breadth50, 1) if breadth50 is not None else None,
                "breadth200": round(breadth200, 1) if breadth200 is not None else None,
                "vix": None, "mult": 0.80}
    st = bench_state(bench).iloc[-1]
    pts = int(st.above200) + int(st.trend) + int(st.above50) + int(breadth50 > 50) + int(breadth200 > 45)
    v = None
    if vix is not None and len(vix):
        v = float(vix.close.iloc[-1])
        pts += 1 if v < 18 else (-1 if v > 24 else 0)
    label = "RISK-ON" if pts >= 4 else ("NEUTRAL" if pts >= 2 else "RISK-OFF")
    return {"label": label, "points": pts, "breadth50": round(breadth50, 1),
            "breadth200": round(breadth200, 1), "vix": v,
            "mult": {"RISK-ON": 1.0, "NEUTRAL": 0.92, "RISK-OFF": 0.80}[label]}
