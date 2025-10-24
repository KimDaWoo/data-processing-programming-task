# src/condscan.py
import argparse
from typing import List, Tuple
import numpy as np
import pandas as pd
from pykrx import stock

from src.utils_dates import last_trading_days


def _get_ohlcv_by_ticker(ymd: str, market: str) -> pd.DataFrame:
    """해당 일자/시장 OHLCV (index=종목코드[str], cols=['종가','거래량'] 등)"""
    df = stock.get_market_ohlcv_by_ticker(ymd, market=market)
    if df is None or df.empty:
        return pd.DataFrame()
    df.index = df.index.astype(str)
    need = [c for c in ["종가", "거래량"] if c in df.columns]
    out = df[need].copy()
    out["종가"] = out["종가"].astype(float)
    out["거래량"] = out["거래량"].astype(float)
    return out


def _names_for(tickers: List[str]) -> dict:
    """종목명 매핑(필요한 종목만 조회)"""
    out = {}
    for t in tickers:
        try:
            out[t] = stock.get_market_ticker_name(t)
        except Exception:
            out[t] = ""
    return out


def scan_market(market: str, days: int, min_rise: float, include_vol: bool = False,
                verbose: bool = False) -> Tuple[pd.DataFrame, List[str]]:
    """
    요구 포맷: | 종목코드 | 종목명 | 최근일 주가 | 주가 상승률 |
    조건:
      1) 최근 'days'거래일 동안 거래량이 '연속 증가'(엄격히 >)
      2) 첫날 대비 마지막 날 누적 수익률 >= min_rise (예: 0.10 = 10%)
    - include_vol=True 이면 vol_t-2, vol_t-1, vol_t 열을 추가 저장
    """
    if days < 3:
        raise ValueError("days는 최소 3이어야 합니다. (최근 3거래일 조건)")

    ds = last_trading_days(days, market=market)
    if verbose:
        print(f"[{market}] trading days used: {ds}")

    # 모든 날짜의 OHLCV 수집
    ohlcvs = {d: _get_ohlcv_by_ticker(d, market) for d in ds}
    # 공통 종목만 대상
    commons = None
    for d, df in ohlcvs.items():
        idx = set(df.index.tolist())
        commons = idx if commons is None else commons.intersection(idx)
    tickers = sorted(list(commons or []))

    if not tickers:
        return pd.DataFrame(columns=["종목코드", "종목명", "최근일 주가", "주가 상승률"]), ds

    # 종가/거래량 패널
    close_panel = pd.concat({d: ohlcvs[d].reindex(tickers)["종가"] for d in ds}, axis=1)
    vol_panel   = pd.concat({d: ohlcvs[d].reindex(tickers)["거래량"] for d in ds}, axis=1)

    # 1) 거래량 연속 증가: 모든 차분이 > 0
    vol_diff = vol_panel.diff(axis=1).iloc[:, 1:]  # 첫 컬럼 제외
    vol_up = (vol_diff > 0).all(axis=1)

    # 2) 누적 상승률: 마지막/첫날 - 1
    ret = close_panel[ds[-1]] / close_panel[ds[0]] - 1.0
    rise_ok = ret >= float(min_rise)

    sel = vol_up & rise_ok
    if sel.sum() == 0:
        return pd.DataFrame(columns=["종목코드", "종목명", "최근일 주가", "주가 상승률"]), ds

    # 기본 출력
    out = pd.DataFrame({
        "최근일 주가": close_panel.loc[sel, ds[-1]],
        "주가 상승률": ret.loc[sel]
    })
    out.index.name = "종목코드"

    # 종목명
    names = _names_for(out.index.tolist())
    out["종목명"] = out.index.map(names)

    # 볼륨 열(옵션) — 마지막 3일만 노출
    if include_vol:
        if len(ds) >= 3:
            d0, d1, d2 = ds[-3], ds[-2], ds[-1]
            out["vol_t-2"] = vol_panel.loc[sel, d0].round().astype("Int64")
            out["vol_t-1"] = vol_panel.loc[sel, d1].round().astype("Int64")
            out["vol_t"]   = vol_panel.loc[sel, d2].round().astype("Int64")

    # 과제 포맷 컬럼 우선 유지 + 정렬
    cols = ["종목코드", "종목명", "최근일 주가", "주가 상승률"]
    out = out.reset_index()
    base = out[cols]
    extra = [c for c in out.columns if c not in cols]  # 옵션 열은 뒤에 붙임
    out = pd.concat([base, out[extra]], axis=1)
    out = out.sort_values("주가 상승률", ascending=False).reset_index(drop=True)
    return out, ds


def main():
    ap = argparse.ArgumentParser(description="조건검색 스캐너(과제 1 포맷)")
    ap.add_argument("--market", required=True, choices=["KOSPI", "KOSDAQ"], help="시장")
    ap.add_argument("--days", type=int, default=3, help="최근 N거래일(기본 3)")
    ap.add_argument("--min-rise", type=float, default=0.10, help="최소 상승률 조건(예: 0.10=10%)")
    ap.add_argument("--out", required=True, help="저장 파일 경로(.csv)")
    ap.add_argument("--with-vol", action="store_true", help="검증용: vol_t-2, vol_t-1, vol_t 열 추가")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    df, ds = scan_market(args.market, args.days, args.min_rise,
                         include_vol=args.with_vol, verbose=args.verbose)

    # 볼륨 열이 있을 땐 정수 표기를 유지하기 위해 float_format 생략
    if args.with_vol:
        df.to_csv(args.out, index=False, encoding="utf-8-sig")
    else:
        df.to_csv(args.out, index=False, encoding="utf-8-sig", float_format="%.4f")

    if args.verbose:
        print(f"Used days: {ds}")
        print(f"Saved: {args.out}")
        print(df.head())


if __name__ == "__main__":
    main()