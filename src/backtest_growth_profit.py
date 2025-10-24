# src/backtest_growth_profit.py
# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from typing import List, Tuple, Dict

import numpy as np
import pandas as pd
from sqlalchemy import text
from pykrx import stock

from src.db import get_engine

# -----------------------------
# 유틸
# -----------------------------
def yyyymmdd(dt) -> str:
    return pd.Timestamp(dt).strftime("%Y%m%d")

def to_krx_trading_day(ymd: str) -> str:
    """달력일을 가장 가까운 영업일 문자열(YYYYMMDD)로 보정"""
    return stock.get_nearest_business_day_in_a_week(ymd)

def _normalize_rebalance_freq(freq: str) -> str:
    f = (freq or "").upper()
    if f.startswith("Q"):
        return "QE"  # QuarterEnd
    return "ME"     # MonthEnd

def month_ends(start: str, end: str, freq: str = "M") -> List[str]:
    norm = _normalize_rebalance_freq(freq)
    rng = pd.date_range(start=start, end=end, freq=norm, inclusive="both")
    days = [to_krx_trading_day(d.strftime("%Y%m%d")) for d in rng]
    return sorted(pd.Index(days, dtype="object").unique().tolist())

def winsorize_z(x: pd.Series, p: float = 0.01) -> pd.Series:
    lo, hi = x.quantile(p), x.quantile(1 - p)
    x = x.clip(lo, hi)
    return (x - x.mean()) / (x.std(ddof=0) + 1e-9)

def get_universe(date_ymd: str, market: str) -> List[str]:
    mkt = None
    if market and market.upper() in ("KOSPI", "KOSDAQ"):
        mkt = market.upper()
    return stock.get_market_ticker_list(date_ymd, market=mkt)

def get_marketcap(date_ymd: str, market: str) -> pd.DataFrame:
    mkt = None if (not market or market.upper() == "ALL") else market.upper()
    df = stock.get_market_cap_by_ticker(date_ymd, market=mkt)
    df.index = df.index.astype(str)
    need = [c for c in ["시가총액"] if c in df.columns]
    return df[need].copy()

# -----------------------------
# 재무 스냅샷 & 점수
# -----------------------------
def load_fin_snapshot(engine, base_year: int, min_hist_years: int = 3) -> pd.DataFrame:
    """
    base_year까지 최근 min_hist_years개년 매출/영업이익을 사용해
    성장(CAGR)과 수익성(영업이익률)을 산출하고 z-score를 만든다.
    """
    y0, y1 = base_year - (min_hist_years - 1), base_year
    sql = text("""
        SELECT 종목코드, 회계년, 매출액, 영업이익
        FROM kse_fin_data
        WHERE 주기='Annual' AND 회계년 BETWEEN :y0 AND :y1
    """)
    df = pd.read_sql(sql, engine, params={"y0": y0, "y1": y1})
    if df.empty:
        return pd.DataFrame()

    cnt = df.groupby("종목코드")["회계년"].nunique()
    ok = cnt[cnt >= min_hist_years].index
    df = df[df["종목코드"].isin(ok)].copy()

    # 피벗
    sales = df.pivot(index="종목코드", columns="회계년", values="매출액")
    op = df.pivot(index="종목코드", columns="회계년", values="영업이익")

    # 성장률(CAGR)
    n = (y1 - y0)
    with np.errstate(divide="ignore", invalid="ignore"):
        growth = (sales[y1] / sales[y0]).replace([np.inf, -np.inf], np.nan)
        growth = growth.pow(1 / max(n, 1)) - 1

        op_margin = (op[y1] / sales[y1]).replace([np.inf, -np.inf], np.nan)

    snap = pd.DataFrame({"성장CAGR": growth, "영업이익률": op_margin}).dropna()

    # 표준화
    snap["z_성장"] = winsorize_z(snap["성장CAGR"])
    snap["z_수익성"] = winsorize_z(snap["영업이익률"])
    snap.index = snap.index.astype(str).str.zfill(6)
    return snap

# -----------------------------
# 포트 구성
# -----------------------------
def select_portfolio_by_factor(snap: pd.DataFrame, factor_col: str,
                               date_ymd: str, market: str,
                               top_n: int = 30, min_cap: float = 5e10) -> pd.DataFrame:
    """
    factor_col 기준 상위 Top N 선택.
    - 시총 필터(min_cap) 및 유니버스(market, date_ymd) 교집합 적용
    """
    if snap is None or snap.empty:
        return pd.DataFrame()

    uni = set(get_universe(date_ymd, market))
    meta = get_marketcap(date_ymd, market)  # 시총
    df = snap.join(meta, how="inner")
    df = df[df.index.isin(uni)]
    if "시가총액" in df.columns:
        df = df[df["시가총액"] >= float(min_cap)]
    if factor_col not in df.columns:
        return pd.DataFrame()

    df = df.sort_values(factor_col, ascending=False).head(int(top_n)).copy()
    df.index = df.index.astype(str).str.zfill(6)
    return df

# -----------------------------
# 가격 & 수익률
# -----------------------------
def fetch_close_panel(tickers: List[str], start_ymd: str, end_ymd: str) -> pd.DataFrame:
    out = {}
    for t in tickers:
        px = stock.get_market_ohlcv_by_date(start_ymd, end_ymd, t)
        if px is None or px.empty:
            continue
        out[t] = px["종가"].astype(float)
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame(out).sort_index()
    df.index = pd.to_datetime(df.index)
    return df

def ew_daily_returns(price_panel: pd.DataFrame) -> pd.Series:
    if price_panel.empty:
        return pd.Series(dtype=float)
    rets = price_panel.pct_change().fillna(0.0)
    return rets.mean(axis=1)

# -----------------------------
# 성과 지표 & 보조
# -----------------------------
def perf_stats(daily: pd.Series) -> Dict[str, float]:
    if daily.empty:
        return {}
    daily = daily.sort_index()
    ann_ret = (1 + daily).prod() ** (252 / len(daily)) - 1
    ann_vol = daily.std(ddof=0) * np.sqrt(252)
    sharpe = 0.0 if ann_vol == 0 else ann_ret / ann_vol
    cum = (1 + daily).cumprod()
    peak = cum.cummax()
    mdd = ((cum / peak) - 1).min()
    return {"CAGR": ann_ret, "AnnVol": ann_vol, "Sharpe": sharpe, "MDD": mdd}

def base_year_for_rebalance(rebalance_ymd: str, fin_lag_months: int = 4) -> int:
    """
    리밸런스 날짜별로 사용할 재무 'base_year' 결정 (룩어헤드 방지).
    - 대부분 12월 결산 가정.
    - ref = d - lag개월
      * ref.month >= 4  → base_year = ref.year - 1
      * ref.month <= 3  → base_year = ref.year - 2
    """
    d = pd.Timestamp(rebalance_ymd)
    ref = d - pd.DateOffset(months=int(fin_lag_months))
    return (ref.year - 1) if ref.month >= 4 else (ref.year - 2)

# -----------------------------
# 백테스트(월말/분기말 리밸런스)
# -----------------------------
def backtest(engine, market: str, start: str, end: str,
             top_n: int, min_cap: float, rebalance: str,
             txcost_bp: float, fin_lag_months: float = 4.0):
    freq = "Q" if (rebalance or "").upper().startswith("Q") else "M"
    rdays = month_ends(start, end, freq=freq)

    snapshot_cache: Dict[int, pd.DataFrame] = {}
    all_daily_rows: List[pd.DataFrame] = []
    picks_log: List[pd.DataFrame] = []

    prev = {"GROWTH": [], "PROFIT": []}

    for i, d in enumerate(rdays):
        # 1) 해당 리밸런스에 사용할 스냅샷 (룩어헤드 방지)
        by = base_year_for_rebalance(d, fin_lag_months)
        if by not in snapshot_cache:
            snap = load_fin_snapshot(engine, by)
            snapshot_cache[by] = snap
        else:
            snap = snapshot_cache[by]

        # 2) 포트 구성 (성장/수익 분리)
        port_g = select_portfolio_by_factor(snap, "z_성장", d, market, top_n=top_n, min_cap=min_cap)
        port_p = select_portfolio_by_factor(snap, "z_수익성", d, market, top_n=top_n, min_cap=min_cap)

        # 보유 구간: [d, next_d]
        start_hold = d
        end_hold = rdays[i + 1] if i + 1 < len(rdays) else end

        for label, port in (("GROWTH", port_g), ("PROFIT", port_p)):
            tickers = port.index.tolist()
            n_new = len(tickers)

            # 회전율 근사(동일가중)
            if i == 0:
                turnover = 1.0 if n_new > 0 else 0.0
            else:
                n_prev = len(prev[label])
                inter = len(set(prev[label]).intersection(tickers))
                w_prev = 0.0 if n_prev == 0 else 1.0 / n_prev
                w_new = 0.0 if n_new == 0 else 1.0 / n_new
                turnover = 1.0 - inter * min(w_prev, w_new)

            # 픽 로그
            if n_new > 0:
                picks_log.append(pd.DataFrame({
                    "portfolio": label,
                    "rebalance_date": d,
                    "ticker": tickers,
                    "score_z": port["z_성장"].values if label == "GROWTH" else port["z_수익성"].values,
                    "mktcap": port["시가총액"].values if "시가총액" in port.columns else np.nan,
                    "base_year": by
                }))

            # 가격 수집 & 일간 수익률
            px = fetch_close_panel(tickers, start_hold, end_hold)
            daily = ew_daily_returns(px)

            # 거래비용 반영(첫날 차감)
            if not daily.empty and txcost_bp > 0:
                cost = (txcost_bp / 10000.0) * float(turnover)
                first_day = daily.index.min()
                daily.loc[first_day] = daily.loc[first_day] - cost

            if not daily.empty:
                first_day = daily.index.min()
                df_period = pd.DataFrame({
                    "date": daily.index,
                    "ret": daily.values,
                    "portfolio": label,
                    "n_holdings": n_new,
                    "turnover": [float(turnover) if ts == first_day else 0.0 for ts in daily.index],
                    "rebalance_date": d,
                    "base_year": by
                })
                all_daily_rows.append(df_period)

            prev[label] = tickers

    if not all_daily_rows:
        return pd.DataFrame(), pd.DataFrame()

    perf_daily = pd.concat(all_daily_rows, ignore_index=True).sort_values("date").reset_index(drop=True)
    picks = pd.concat(picks_log, ignore_index=True) if picks_log else pd.DataFrame()
    return perf_daily, picks

# -----------------------------
# CLI
# -----------------------------
def main():
    ap = argparse.ArgumentParser(description="Backtest: Growth vs Profitability (룩어헤드 제거)")
    ap.add_argument("--market", default="KOSPI", choices=["KOSPI", "KOSDAQ", "ALL"])
    ap.add_argument("--start", required=False, default="20240102",
                    help="YYYYMMDD (첫 달의 첫 영업일 또는 초반 날짜)")
    ap.add_argument("--end", required=False, default=datetime.today().strftime("%Y%m%d"))
    ap.add_argument("--top-n", type=int, default=30)
    ap.add_argument("--min-cap", type=float, default=5e10, help="최소 시총(원)")
    ap.add_argument("--rebalance", default="M", help="M or Q")
    ap.add_argument("--txcost-bp", type=float, default=10.0, help="왕복 비용(bp)")
    ap.add_argument("--fin-lag-months", type=int, default=4, help="재무 공시 레이그(개월)")
    ap.add_argument("--outdir", default="results")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)

    eng = get_engine()
    perf_daily, picks = backtest(
        eng, args.market, args.start, args.end,
        top_n=args.top_n, min_cap=args.min_cap,
        rebalance=args.rebalance, txcost_bp=args.txcost_bp,
        fin_lag_months=args.fin_lag_months
    )

    if perf_daily.empty:
        print("No daily returns produced. Check parameters/data window.")
        sys.exit(1)

    # 누적수익 곡선(두 포트)
    s = perf_daily.copy()
    s["date"] = pd.to_datetime(s["date"])
    s = s.sort_values("date")
    cum_curves = {}
    for label, grp in s.groupby("portfolio"):
        daily_series = grp.set_index("date")["ret"].sort_index()
        cum_curves[label] = (1 + daily_series).cumprod()

    ax = None
    for label in ("GROWTH", "PROFIT"):
        if label in cum_curves:
            ax = cum_curves[label].plot(ax=ax, label=label)
    if ax is not None:
        ax.set_title(f"CumReturn: {args.market} Growth vs Profit (Top{args.top_n}, mincap={args.min_cap/1e8:.0f}억원, {args.rebalance})")
        ax.set_xlabel("date")
        ax.legend()
        fig = ax.get_figure()
        fig.savefig(f"{args.outdir}/perf_cum_returns.png", bbox_inches="tight")
        fig.clf()

    # 월간 수익률 테이블 (행=포트, 열=월)
    s["month"] = s["date"].dt.to_period("M")
    monthly_tbl = s.groupby(["portfolio", "month"])["ret"].apply(lambda x: (1 + x).prod() - 1).unstack("month")
    monthly_tbl.columns = monthly_tbl.columns.astype(str)

    # 지표 (포트별)
    metrics = []
    for label, grp in s.groupby("portfolio"):
        dseries = grp.set_index("date")["ret"].sort_index()
        m = perf_stats(dseries)
        m["portfolio"] = label
        metrics.append(m)
    metrics_df = pd.DataFrame(metrics)[["portfolio", "CAGR", "AnnVol", "Sharpe", "MDD"]]

    # 운영 통계(월별 평균 보유/회전율)
    ops = s.groupby(["portfolio", "month"]).agg(
        avg_n_holdings=("n_holdings", "mean"),
        turnover=("turnover", "sum")
    ).reset_index()
    ops["month"] = ops["month"].astype(str)

    # 메타
    meta = pd.DataFrame({
        "param": ["market", "start", "end", "top_n", "min_cap", "rebalance", "txcost_bp", "fin_lag_months"],
        "value": [args.market, args.start, args.end, args.top_n, args.min_cap, args.rebalance, args.txcost_bp, args.fin_lag_months]
    })

    # Excel 저장
    out_xlsx = f"{args.outdir}/perf_report.xlsx"
    with pd.ExcelWriter(out_xlsx) as xw:
        s[["date", "portfolio", "ret", "n_holdings", "turnover", "rebalance_date", "base_year"]].to_excel(
            xw, sheet_name="daily_returns", index=False
        )
        monthly_tbl.to_excel(xw, sheet_name="monthly_returns")
        picks.to_excel(xw, sheet_name="picks", index=False)
        metrics_df.to_excel(xw, sheet_name="metrics", index=False)
        meta.to_excel(xw, sheet_name="meta", index=False)
        ops.to_excel(xw, sheet_name="ops", index=False)

    print("Saved:",
          f"{args.outdir}/perf_cum_returns.png",
          out_xlsx, sep="\n")


if __name__ == "__main__":
    main()