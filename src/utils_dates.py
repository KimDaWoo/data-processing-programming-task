# src/utils_dates.py
from __future__ import annotations

from datetime import datetime, timedelta
from pykrx import stock


def last_trading_days(n: int = 4, market: str | None = None, probe: str | None = None):
    """
    최근 n개 '거래일(영업일)'을 YYYYMMDD 문자열 리스트로 반환.
    - market: "KOSPI" | "KOSDAQ" | None
    - probe 가 주어지면 해당 종목으로 달력을 산출 (없으면 market의 임의 티커로 자동선정)
    """
    end = datetime.today().strftime("%Y%m%d")
    start = (datetime.today() - timedelta(days=30)).strftime("%Y%m%d")

    # 1) 달력 산출용 probe 선정
    if probe is None:
        # 해당 시장에서 아무 티커나 1개 선택 (가장 안전한 방식)
        try:
            tickers = stock.get_market_ticker_list(end, market=market if market in ("KOSPI", "KOSDAQ") else None)
            probe = str(tickers[0]) if tickers else "005930"  # fallback
        except Exception:
            probe = "005930"

    # 2) 해당 probe의 시세 달력으로 거래일 확보
    cal = stock.get_market_ohlcv_by_date(start, end, probe)
    days = cal.index.strftime("%Y%m%d").tolist() if cal is not None and not cal.empty else []
    if len(days) < n:
        raise RuntimeError(f"거래일 확보 실패(필요 {n}, 확보 {len(days)})")
    return days[-n:]
