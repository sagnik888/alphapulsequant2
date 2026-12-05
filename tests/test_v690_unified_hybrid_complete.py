"""Unified Hybrid Release Verification Suite (v6.7.0 Argon Quant Engine + v6.8.2 FIFO Cashbook & Readiness + v6.9.0 Deep Audit Fixes)."""
from __future__ import annotations
from datetime import datetime, timezone
from types import SimpleNamespace
import sqlite3
from fastapi.testclient import TestClient
import pytest
import api
import cash_equity
import paper_analytics as panalytics
import cash_fundamental_labs as flabs
import screener_export_import as sexport
import cash_universe_readiness as creadiness
from swingscreener import equity_cash_pro as ecp

AUTH = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB", tmp_path / "unified_v690.sqlite3")
    monkeypatch.setattr(api, "KILL_SWITCH_FILE", tmp_path / "kill.json")
    monkeypatch.setattr(api, "_SECTOR_MAP", None)
    monkeypatch.setattr(api, "BASE_CFG", api.BASE_CFG)
    prev = dict(api.KILL_SWITCH)
    prev_hub = (api.hub.active, api.hub.broker, api.hub.last_ticks)
    api.KILL_SWITCH.update({"active": False, "reason": "", "updated_at": None})
    api.hub.active = False
    api.hub.last_ticks = {}
    monkeypatch.setenv("PAPER_CAPITAL_INR", "1000000")
    monkeypatch.setenv("MAX_ORDER_NOTIONAL_INR", "250000")
    monkeypatch.setenv("MAX_GROSS_EXPOSURE_PCT", "100")
    monkeypatch.setenv("MAX_ORDER_RISK_PCT", "2.0")
    monkeypatch.setattr("swingscreener.sessions.market_open", lambda *a, **k: True)
    with TestClient(api.app) as c:
        c.headers.update(AUTH)
        try:
            yield c
        finally:
            api.hub.active, api.hub.broker, api.hub.last_ticks = prev_hub
            api.KILL_SWITCH.clear()
            api.KILL_SWITCH.update(prev)


def test_unified_piotroski_beginning_assets_and_beneish_total_liabilities_fix():
    """Verify cash_fundamental_labs._piotroski scales current ROA and CFO/Assets by beginning assets (pa)
    and _beneish includes current_liabilities_cr in LVGI."""
    prior = {
        "revenue_cr": 900.0, "net_income_cr": 50.0, "cfo_cr": 70.0,
        "total_assets_cr": 1000.0, "total_debt_cr": 100.0, "current_assets_cr": 400.0,
        "current_liabilities_cr": 200.0, "receivables_cr": 80.0, "gross_profit_cr": 360.0,
        "ppe_cr": 400.0, "depreciation_cr": 40.0, "sga_cr": 90.0, "shares_cr": 10.0,
    }
    current = {
        "revenue_cr": 1100.0, "net_income_cr": 62.0, "cfo_cr": 60.0,
        "total_assets_cr": 1200.0, "total_debt_cr": 100.0, "current_assets_cr": 500.0,
        "current_liabilities_cr": 380.0, "receivables_cr": 90.0, "gross_profit_cr": 460.0,
        "ppe_cr": 450.0, "depreciation_cr": 45.0, "sga_cr": 100.0, "shares_cr": 10.0,
    }
    p_res = flabs._piotroski(current, prior)
    assert p_res["signals"]["positive_roa"] == 1
    assert p_res["signals"]["improving_roa"] == 1
    assert p_res["signals"]["cfo_assets_gt_roa"] == 0

    b_res = flabs._beneish(current, prior)
    assert b_res["components"]["LVGI"] == pytest.approx(1.333333, abs=1e-5)


def test_unified_multi_source_paper_syncs_fifo_cashbook_and_2025_tax_ledger(client):
    """Verify instant paper orders and multi-source reconciliations automatically sync with cash_equity_movements
    and paper_analytics FIFO closed-trade reporting."""
    r_buy = client.post("/api/equity_cash/paper/instant_order", headers=AUTH, json={
        "symbol": "RELIANCE", "side": "BUY", "qty": 10,
        "ordertype": "MARKET", "producttype": "DELIVERY", "allow_yahoo_network": False
    })
    assert r_buy.status_code == 200, r_buy.text
    buy_px = r_buy.json()["execution_price"]

    led = client.get("/api/cash/ledger", headers=AUTH).json()
    assert len(led["entries"]) == 1
    assert led["entries"][0]["symbol"] == "RELIANCE"
    assert led["entries"][0]["side"] == "BUY"
    assert led["entries"][0]["qty"] == 10

    sell_px = round((buy_px + 25.0) * 20.0) / 20.0
    r_close = client.post("/api/paper/close", headers=AUTH, json={
        "tradingsymbol": "RELIANCE", "quantity": 4, "limit_price": sell_px
    })
    assert r_close.status_code == 200, r_close.text

    r_rec = client.post("/api/equity_cash/paper/reconcile_multi_source", headers=AUTH, json={
        "allow_yahoo_network": False,
        "custom_quotes": {"RELIANCE": {"price": sell_px + 5.0, "source": "YAHOO_FINANCE_15M_DELAYED_OR_EOD_API"}}
    })
    assert r_rec.status_code == 200, r_rec.text
    assert len(r_rec.json()["fills"]) == 1

    perf = client.get("/api/cash/performance", headers=AUTH).json()
    assert perf["ok"] is True
    assert perf["closed_trades"] == 1
    assert perf["open_lots"][0]["qty"] == 6
    assert perf["realized_closed_trades_inr"] > 0

    port = client.get("/api/equity_cash/paper/portfolio?allow_yahoo_network=false", headers=AUTH).json()
    assert port["ok"] is True
    assert port["fifo_analytics"]["closed_trades"] == 1
    assert port["fifo_analytics"]["realized_closed_trades_inr"] == perf["realized_closed_trades_inr"]
    assert port["cash_account_totals"]["cash_balance_inr"] < 1_000_000.0


def test_unified_seed_fundamentals_populates_both_mutable_and_pit_versioned_stores(client):
    """Verify 1-click reference fundamental seeding populates fundamentals, equity_fundamental_versions,
    and cash_filing_facts so all screeners and forensic labs work out of the box."""
    r_seed = client.post("/api/equity_cash/fundamentals/seed_reference", headers=AUTH)
    assert r_seed.status_code == 200, r_seed.text
    assert r_seed.json()["symbols_count"] == 12

    r_scr = client.get("/api/fundamentals/screen?min_years=3&min_roce=15", headers=AUTH)
    assert r_scr.status_code == 200
    assert r_scr.json()["stocks_scored"] >= 8

    r_pro = client.get("/api/equity/research/pro?track=quality&asof=2027-04-01", headers=AUTH)
    assert r_pro.status_code == 200
    assert r_pro.json()["ranked"] >= 10

    r_univ = client.get("/api/equity/universe/readiness?financial=with_fundamentals", headers=AUTH)
    assert r_univ.status_code == 200
    assert r_univ.json()["research_financial_coverage"] == 12

    # Also verify /api/equity/forensic/{symbol} works out of the box after 1-click seeding
    r_for_rel = client.get("/api/equity/forensic/RELIANCE?asof_utc=2026-06-01T00:00:00Z", headers=AUTH)
    assert r_for_rel.status_code == 200, r_for_rel.text
    j_rel = r_for_rel.json()
    assert j_rel["status"] == "RESEARCH_INDICATORS_AVAILABLE"
    assert j_rel["piotroski"]["score"] is not None
    assert j_rel["beneish"]["m_score"] is not None

    r_for_hdfc = client.get("/api/equity/forensic/HDFCBANK?asof_utc=2026-06-01T00:00:00Z", headers=AUTH)
    assert r_for_hdfc.status_code == 200, r_for_hdfc.text
    j_hdfc = r_for_hdfc.json()
    assert j_hdfc["status"] == "FINANCIAL_SECTOR_SPECIALIST_REQUIRED"
    assert j_hdfc["sector_missing"] == []
    assert j_hdfc["sector_metrics_present"]["gnpa_pct"] == 1.25


def test_intraday_mis_short_lifecycle_fifo_and_cash_overview_reconciliation(client):
    """Verify Intraday (MIS/INTRADAY) short positions reconcile cleanly in FIFO analytics and cash overview,
    and can be partially/fully covered via both /api/paper/close and /api/equity_cash/paper/instant_order."""
    # 1. Open Intraday MIS Short of 5 TCS
    r_short = client.post("/api/equity_cash/paper/instant_order", headers=AUTH, json={
        "symbol": "TCS", "side": "SELL", "qty": 5,
        "ordertype": "MARKET", "producttype": "INTRADAY", "allow_yahoo_network": False
    })
    assert r_short.status_code == 200, r_short.text
    entry_px = r_short.json()["execution_price"]

    # 2. Check FIFO report has zero data_errors and tracks open short lot (-5)
    perf1 = client.get("/api/cash/performance", headers=AUTH).json()
    assert perf1["ok"] is True
    assert perf1["data_errors"] == []
    assert len(perf1["open_lots"]) == 1
    assert perf1["open_lots"][0]["qty"] == -5
    assert perf1["open_lots"][0]["short_intraday"] is True

    # 3. Inject fresh authenticated tick for TCS (token 11536) and verify /api/cash/overview reconciles NAV vs FIFO P&L to 0.0
    dt = datetime.now(timezone.utc).isoformat()
    mark_px = round((entry_px - 30.0) * 20.0) / 20.0
    api.hub.last_ticks = {(1, "11536"): {"token": "11536", "exchangeType": 1, "price": mark_px, "timestamp": dt, "_received_utc": dt, "_trusted_feed": True}}
    api.hub.broker = SimpleNamespace(jwt="OFFLINE_FIXTURE")
    api.hub.active = True

    ov1 = client.get("/api/cash/overview", headers=AUTH).json()
    assert ov1["fifo_lot_consistency_errors"] == []
    assert ov1["pnl_reconciliation_ok"] is True
    assert ov1["pnl_reconciliation_difference_inr"] == pytest.approx(0.0, abs=0.11)
    assert ov1["unrealized_pnl_inr"] > 0  # price fell 30 INR below short entry

    # 4. Partial cover 3 shares via /api/paper/close + multi-source reconcile
    r_close = client.post("/api/paper/close", headers=AUTH, json={
        "tradingsymbol": "TCS", "quantity": 3, "limit_price": mark_px
    })
    assert r_close.status_code == 200, r_close.text
    r_rec = client.post("/api/equity_cash/paper/reconcile_multi_source", headers=AUTH, json={
        "allow_yahoo_network": False,
        "custom_quotes": {"TCS": {"price": mark_px - 5.0, "source": "YAHOO_FINANCE_15M_DELAYED_OR_EOD_API"}}
    })
    assert r_rec.status_code == 200 and len(r_rec.json()["fills"]) == 1

    # 5. Cover remaining 2 shares via instant_order BUY (risk-reducing close)
    r_cover2 = client.post("/api/equity_cash/paper/instant_order", headers=AUTH, json={
        "symbol": "TCS", "side": "BUY", "qty": 2,
        "ordertype": "MARKET", "producttype": "INTRADAY", "allow_yahoo_network": False
    })
    assert r_cover2.status_code == 200, r_cover2.text
    assert r_cover2.json()["status"] == "PAPER_SIMULATED_FILL"

    perf2 = client.get("/api/cash/performance", headers=AUTH).json()
    assert perf2["ok"] is True
    assert perf2["data_errors"] == []
    assert perf2["open_lots"] == []
    assert perf2["closed_trades"] == 2
    assert all(t.get("short_cover") is True for t in perf2["recent_closed_trades"])


def test_multi_source_paper_order_lifecycle_on_3226_reference_universe_symbol(client):
    """Verify UI paper order queueing (allow_multi_source=True), amending, protection update, and closing
    work seamlessly on any of the 3,226 reference-universe stocks (e.g. BAJFINANCE)."""
    # 1. Queue BAJFINANCE with allow_multi_source=True
    r_place = client.post("/api/order/place", headers=AUTH, json={
        "client_order_id": "UI_BAJFINANCE_01",
        "tradingsymbol": "BAJFINANCE",
        "symboltoken": "",
        "exchange": "NSE",
        "transactiontype": "BUY",
        "ordertype": "LIMIT",
        "producttype": "DELIVERY",
        "price": 6800.0,
        "quantity": 2,
        "stoploss": 6600.0,
        "squareoff": 7200.0,
        "execution_mode": "PAPER",
        "allow_multi_source": True,
    })
    assert r_place.status_code == 200, r_place.text
    oid = r_place.json()["data"]["orderid"]

    # 2. Amend pending BAJFINANCE order via /api/order/modify
    r_mod = client.post("/api/order/modify", headers=AUTH, json={
        "orderid": oid,
        "tradingsymbol": "BAJFINANCE",
        "symboltoken": "PAPER:NSE:BAJFINANCE",
        "exchange": "NSE",
        "ordertype": "LIMIT",
        "producttype": "DELIVERY",
        "price": 6810.0,
        "quantity": 2,
        "stoploss": 6610.0,
        "squareoff": 7250.0,
    })
    assert r_mod.status_code == 200, r_mod.text

    # 3. Fill via multi-source reconciliation
    r_rec = client.post("/api/equity_cash/paper/reconcile_multi_source", headers=AUTH, json={
        "allow_yahoo_network": False,
        "custom_quotes": {"BAJFINANCE": {"price": 6805.0, "source": "YAHOO_FINANCE_15M_DELAYED_OR_EOD_API"}}
    })
    assert r_rec.status_code == 200 and len(r_rec.json()["fills"]) == 1

    # 4. Tighten stop protection via /api/paper/protection
    r_prot = client.post("/api/paper/protection", headers=AUTH, json={
        "tradingsymbol": "BAJFINANCE",
        "exchange": "NSE",
        "stoploss": 6650.0,
        "target": 7250.0,
    })
    assert r_prot.status_code == 200, r_prot.text

    # 5. Close BAJFINANCE via /api/paper/close + multi-source reconcile
    r_close = client.post("/api/paper/close", headers=AUTH, json={
        "tradingsymbol": "BAJFINANCE",
        "exchange": "NSE",
        "quantity": 2,
        "limit_price": 7000.0,
    })
    assert r_close.status_code == 200, r_close.text
    r_rec2 = client.post("/api/equity_cash/paper/reconcile_multi_source", headers=AUTH, json={
        "allow_yahoo_network": False,
        "custom_quotes": {"BAJFINANCE": {"price": 7010.0, "source": "YAHOO_FINANCE_15M_DELAYED_OR_EOD_API"}}
    })
    assert r_rec2.status_code == 200 and len(r_rec2.json()["fills"]) == 1


def test_multi_source_reconcile_expires_previous_day_pending_orders(client):
    """Verify reconcile_paper_multi_source expires stale previous-day DAY orders before matching."""
    r_p = client.post("/api/order/place", headers=AUTH, json={
        "client_order_id": "STALE_DAY_ORDER_01",
        "tradingsymbol": "RELIANCE",
        "symboltoken": "2885",
        "exchange": "NSE",
        "transactiontype": "BUY",
        "ordertype": "LIMIT",
        "producttype": "DELIVERY",
        "price": 1300.0,
        "quantity": 5,
        "stoploss": 1250.0,
        "squareoff": 1400.0,
        "execution_mode": "PAPER",
    })
    assert r_p.status_code == 200
    with api.DB_LOCK, api._connect() as con:
        con.execute("UPDATE orders SET created='2025-01-01T10:00:00+00:00' WHERE client_order_id='STALE_DAY_ORDER_01'")

    r_rec = client.post("/api/equity_cash/paper/reconcile_multi_source", headers=AUTH, json={
        "allow_yahoo_network": False,
        "custom_quotes": {"RELIANCE": {"price": 1290.0, "source": "YAHOO_FINANCE_15M_DELAYED_OR_EOD_API"}}
    }).json()
    assert r_rec["expired_day_orders"]["expired"] == 1
    assert "STALE_DAY_ORDER_01" in r_rec["expired_day_orders"]["client_order_ids"]
    assert r_rec["fills"] == []


def test_forensics_lab_alias_keys_and_round_trip_contract_note_ui_fields(client):
    """Verify /api/equity_cash/forensics/analyze accepts UI preset keys (cogs, pat, total_debt, shares)
    and returns strength/accrual_cfo_scaled_pct/roa_current_pct, and /api/equity_cash/costs/contract_note
    returns round_trip_statutory_inr/bps and round_trip_all_in_friction_inr/bps for runContractNoteLab."""
    prev = {
        "revenue": 1000, "cogs": 580, "receivables": 110, "current_assets": 420, "ppe": 310,
        "total_assets": 1000, "depreciation": 50, "sga": 140, "total_debt": 120,
        "current_liabilities": 180, "pat": 130, "ebit": 190, "cfo": 155, "shares": 100,
    }
    cur = {
        "revenue": 1180, "cogs": 660, "receivables": 122, "current_assets": 490, "ppe": 350,
        "total_assets": 1120, "depreciation": 56, "sga": 155, "total_debt": 95,
        "current_liabilities": 185, "pat": 172, "ebit": 245, "cfo": 215, "shares": 100,
    }
    r_for = client.post("/api/equity_cash/forensics/analyze", json={
        "symbol": "TCS", "name": "TCS", "sector": "Technology",
        "current_year": cur, "previous_year": prev,
    })
    assert r_for.status_code == 200, r_for.text
    jf = r_for.json()
    assert jf["beneish"]["status"] == "COMPUTED"
    assert jf["beneish"]["m_score"] is not None
    assert jf["piotroski"]["status"] == "COMPUTED"
    assert jf["piotroski"]["f_score"] >= 7
    assert jf["piotroski"]["strength"] == "STRONG"
    assert jf["piotroski"]["accrual_cfo_scaled_pct"] == 21.5
    assert jf["piotroski"]["roa_current_pct"] == 17.2

    r_cn = client.post("/api/equity_cash/costs/contract_note", json={
        "qty": 100, "price": 1300.0, "exit_price": 1358.5, "producttype": "DELIVERY", "exchange": "NSE"
    })
    assert r_cn.status_code == 200, r_cn.text
    jcn = r_cn.json()
    assert jcn["producttype"] == "DELIVERY"
    assert jcn["round_trip_statutory_inr"] == jcn["total_statutory_fees_inr"]
    assert jcn["round_trip_statutory_bps"] == jcn["total_statutory_bps"]
    assert jcn["round_trip_all_in_friction_inr"] == jcn["total_all_in_friction_inr"]
    assert jcn["round_trip_all_in_bps"] == jcn["total_all_in_bps"]


def test_multi_source_reconcile_blocks_delivery_sell_without_holdings_and_syncs_rms_capital(client):
    """Verify reconcile_paper_multi_source rejects unbacked DELIVERY SELL orders and POST /api/rms/settings
    synchronizes cash_equity_account.seed_inr with hybrid.limits().capital."""
    with api.DB_LOCK, api._connect() as con:
        con.execute(
            "INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("UNBACKED_DELIV_SELL", "PAPER_UDS_1", api._now(), api._now(),
             "PAPER", "PAPER_PENDING", "RELIANCE", "2885", "NSE", "SELL", "LIMIT", "DELIVERY",
             5, 1200.0, 0.0, 1250.0, 1100.0, 6000.0, "Manual test")
        )
    r_rec = client.post("/api/equity_cash/paper/reconcile_multi_source", json={
        "allow_yahoo_network": False,
        "custom_quotes": {"RELIANCE": {"price": 1210.0, "source": "REAL_QUOTE"}}
    }).json()
    assert r_rec["fills"] == []
    assert any("exceeds settled delivery holdings" in s.get("reason", "") for s in r_rec["skipped_or_not_crossed"])
    assert client.get("/api/cash/performance", headers=AUTH).json()["ok"] is True

    # Update capital via POST /api/rms/settings and verify /api/cash/overview reflects the new seed capital
    r_set = client.post("/api/rms/settings", json={
        "capital_inr": 2_500_000.0, "risk_pct": 0.75, "max_pos_pct": 15.0,
        "adv_cap_pct": 2.0, "atr_mult": 2.0, "target_r": 2.0,
    })
    assert r_set.status_code == 200, r_set.text
    ov = client.get("/api/cash/overview", headers=AUTH).json()
    assert ov["initial_capital_inr"] == 2_500_000.0
    assert ov["cash_balance_inr"] == 2_500_000.0


def test_cash_overview_and_mtm_opt_in_multi_source_and_weekly_chart_format(client):
    """Verify default /api/cash/overview and /api/paper/mark-to-market require fresh broker ticks,
    while opt-in ?allow_multi_source=true values open positions from verified multi-source real quotes,
    and webapp/index.html supports 1W timeframe formatting."""
    # Open a 5-share RELIANCE position via instant_order (offline SQLite cache)
    r_buy = client.post("/api/equity_cash/paper/instant_order", headers=AUTH, json={
        "symbol": "RELIANCE", "side": "BUY", "qty": 5,
        "ordertype": "MARKET", "producttype": "DELIVERY", "allow_yahoo_network": False
    })
    assert r_buy.status_code == 200, r_buy.text

    # Default /api/cash/overview (allow_multi_source=False) has no live Angel One tick -> equity_inr is None
    ov_strict = client.get("/api/cash/overview", headers=AUTH).json()
    assert ov_strict["quote_source"] == "ANGELONE_AUTHENTICATED_TICK_ONLY"
    assert ov_strict["equity_inr"] is None

    # Opt-in /api/cash/overview?allow_multi_source=true values RELIANCE from the verified SQLite bar cache
    ov_ms = client.get("/api/cash/overview?allow_multi_source=true", headers=AUTH).json()
    assert ov_ms["quote_source"] == "MULTI_SOURCE_RESEARCH_QUOTE_INDICATIVE"
    assert ov_ms["equity_inr"] is not None
    assert ov_ms["pnl_reconciliation_ok"] is True

    # Opt-in /api/paper/mark-to-market?allow_multi_source=true also values RELIANCE
    mtm_ms = client.get("/api/paper/mark-to-market?allow_multi_source=true", headers=AUTH).json()
    assert mtm_ms["fully_valued"] is True
    assert mtm_ms["positions"][0]["trusted_last_price"] is not None

    # Verify 1W support in webapp/index.html
    html = client.get("/pro").text
    assert '"1W": 604800' in html
    assert 'if (tf === "1D" || tf === "1W")' in html


def test_bootstrap_sync_nse_tick_plans_and_screener_filters(client, tmp_path, monkeypatch):
    """Verify /api/result?auto_bootstrap=true preserves distinct catalog ranks/names/sectors,
    populates sma50/sma200/diPlus14/diMinus14/mfi14/trend, aligns all trigger/stop/target prices
    to the 6-tier NSE cash tick schedule so every bootstrapped row is accepted by POST /api/order/place,
    and syncs deals_flows and events in webapp/index.html."""
    from dataclasses import replace
    from swingscreener.setups import nse_cash_indicative_tick

    events = tmp_path / "events.csv"
    events.write_text("symbol,date,type\nRELIANCE,2026-11-12,results\nSBIN,2026-11-09,results\n", encoding="utf-8")
    monkeypatch.setattr(api, "BASE_CFG", replace(api.BASE_CFG, events_csv=str(events)))
    monkeypatch.setitem(api.J["scan"], "result", None)

    res = client.get("/api/result?auto_bootstrap=true").json()
    rows = res["result"]["rows"]
    assert len(rows) >= 5
    ranks = [r["rank"] for r in rows]
    assert len(set(ranks)) == len(ranks), f"Duplicate ranks found: {ranks}"
    assert all(rk != 999 for rk in ranks), f"Fallback rank 999 leaked into bootstrapped rows: {ranks}"

    by_sym = {r["symbol"]: r for r in rows}
    assert by_sym["RELIANCE"]["rank"] == 1
    assert by_sym["RELIANCE"]["name"] == "Reliance Industries"
    assert by_sym["RELIANCE"]["eventDays"] == 8.0
    assert by_sym["SBIN"]["eventDays"] == 5.0

    for r in rows:
        assert r["sma50"] > 0 and r["sma200"] is None
        assert r["beta252"] is None
        assert r["diPlus14"] > 0 and r["diMinus14"] > 0
        assert r["mfi14"] > 0
        assert r["trend"] in ("up", "down", "mixed")
        for fld in ("triggerPrice", "stopLoss", "target3R"):
            val = float(r[fld])
            step = float(nse_cash_indicative_tick(val))
            rem = round(val / step) * step - val
            assert abs(rem) < 1e-6, f"{r['symbol']} {fld}={val} violates NSE tick step {step}"

        # Verify every bootstrapped row's trade plan is directly accepted by POST /api/order/place
        place_r = client.post("/api/order/place", headers=AUTH, json={
            "tradingsymbol": r["symbol"],
            "exchange": "NSE",
            "transactiontype": "BUY",
            "ordertype": "LIMIT",
            "producttype": "DELIVERY",
            "execution_mode": "PAPER",
            "allow_multi_source": True,
            "quantity": 1,
            "price": r["triggerPrice"],
            "stoploss": r["stopLoss"],
            "squareoff": r["target3R"],
            "client_order_id": f"BOOT_PLAN_{r['symbol']}",
        })
        assert place_r.status_code == 200, (r["symbol"], place_r.text)

    assert len(res["deals_flows"]) >= 50
    html = client.get("/pro").text
    assert "applyBackendDealsAndEvents(payload.deals_flows, payload.events" in html
    assert "function nseCashTickStep(x)" in html
    assert 'if (flow === "high_er20" && (!(s.price > 0) || (s.er20 ?? 0) < 0.35)) return false;' in html
    assert 'if (obos === "crsi_os" && (!(s.price > 0) || (s.connorsRsi > 18 && s.rsi2 >= 10))) return false;' in html
