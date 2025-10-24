# 데이터처리프로그래밍 – 중간고사 대체과제
조건검색 스캐너(과제 1) + KOSPI 성장성/수익성 포트 비교 백테스트(과제 2) 코드 저장소.

> 이 README만 보고도 환경 설정 → 실행 → 결과 검증까지 재현할 수 있게 작성했습니다.

---

## 1) 개요
- **과제 1**: PyKRX 데이터를 사용하여 **최근 3거래일 연속 거래량 증가** AND **3일 누적 상승률 ≥ 10%** 조건을 만족하는 종목을 **KOSPI/KOSDAQ 구분**으로 출력합니다. 실행 시점의 **최신(가장 최근 영업일)** 기준으로 결과를 산출합니다.
- **과제 2**: KOSPI 기업 중 **성장성 우량 포트(GROWTH)** vs **수익성 우량 포트(PROFIT)** 두 포트를 구성하고 **누적수익 곡선과 성과지표**(CAGR/AnnVol/Sharpe/MDD)를 비교합니다. **룩어헤드 방지(재무 공시 레이그 4개월)**를 적용했습니다.

---

## 2) 저장소 구조
```
.
├─ .env                        # MySQL 접속 정보(.gitignore 권장)
├─ requirements.txt
├─ data/
│  ├─ kospi_price_2025.csv     # (예시 데이터)
│  └─ sql/
│     ├─ stock_db_kor_sector.sql
│     └─ stock_db_kse_fin_data.sql   # kse_fin_data 스키마/예시 적재 스크립트
├─ notebooks/
│  └─ 재무성과_Back_testing2025.ipynb
├─ src/
│  ├─ condscan.py              # 과제 1: 조건검색 스캐너
│  ├─ backtest_growth_profit.py# 과제 2: 성장 vs 수익 백테스트
│  ├─ utils_dates.py           # 시장별 최근 N거래일 계산
│  └─ db.py                    # SQLAlchemy 엔진(.env 기반)
└─ results/                    # 실행 결과(자동 생성)
   ├─ condscan_YYYYMMDD_kospi.csv
   ├─ condscan_YYYYMMDD_kosdaq.csv
   ├─ perf_cum_returns.png
   └─ perf_report.xlsx
```

---

## 3) 환경 준비
- Python 3.11+
- 패키지 설치
  ```bash
  pip install -r requirements.txt
  ```
- **.env** 예시(로컬에만 보관):
  ```ini
  MYSQL_USER=your_user
  MYSQL_PASSWORD=your_password
  MYSQL_HOST=127.0.0.1
  MYSQL_PORT=3306
  MYSQL_DB=stock_db
  ```

### (과제 2 전용) DB 테이블
- MySQL에 `kse_fin_data` 테이블이 필요합니다. 연간(Annual) 재무 기준으로 **종목코드, 회계년, 매출액, 영업이익, 주기** 컬럼을 사용합니다.  
- 예시 스키마/적재 스크립트: `data/sql/stock_db_kse_fin_data.sql` 참조.

---

## 4) 빠른 실행 가이드

### 4.1 과제 1 — 조건검색 스캐너
**PowerShell (Windows)**
```powershell
$D = Get-Date -Format 'yyyyMMdd'
python -m src.condscan --market KOSPI  --days 3 --min-rise 0.10 --with-vol --out "results/condscan_${D}_kospi_withvol.csv" --verbose
python -m src.condscan --market KOSDAQ --days 3 --min-rise 0.10 --with-vol --out "results/condscan_${D}_kosdaq_withvol.csv" --verbose
```
**macOS/Linux (bash)**
```bash
D=$(date +%Y%m%d)
python -m src.condscan --market KOSPI  --days 3 --min-rise 0.10 --with-vol --out "results/condscan_${D}_kospi_withvol.csv" --verbose
python -m src.condscan --market KOSDAQ --days 3 --min-rise 0.10 --with-vol --out "results/condscan_${D}_kosdaq_withvol.csv" --verbose
```
- 기본 출력 컬럼(고정): `종목코드 | 종목명 | 최근일 주가 | 주가 상승률`  
- `--with-vol` 사용 시 검증용 컬럼이 뒤에 추가됩니다: **`vol_t-2`, `vol_t-1`, `vol_t`**
- 정렬: **주가 상승률 내림차순**  
- 실행할 때마다 **최근 3거래일** 구간으로 자동 갱신

> 검수 시에는 `vol_t-2 < vol_t-1 < vol_t`가 **엄격히 참(>)**인지 확인하면 됩니다.

---

### 4.2 과제 2 — 성장 vs 수익 포트 비교(룩어헤드 제거)
**PowerShell (Windows)**
```powershell
$S = "20240102"
$E = (Get-Date -Format 'yyyyMMdd')
python -m src.backtest_growth_profit --market KOSPI --start $S --end $E `
  --top-n 30 --min-cap 5e10 --rebalance M --txcost-bp 10 --fin-lag-months 4 --outdir results
```
**macOS/Linux (bash)**
```bash
S=20240102
E=$(date +%Y%m%d)
python -m src.backtest_growth_profit --market KOSPI --start $S --end $E \
  --top-n 30 --min-cap 5e10 --rebalance M --txcost-bp 10 --fin-lag-months 4 --outdir results
```
- **룩어헤드 방지**: 리밸런스 월말 `d` 기준 **공시 레이그 4개월**을 두고 `base_year`를 산정하여 해당 연도 재무만 사용
- **결과물**
  - `results/perf_cum_returns.png` : GROWTH vs PROFIT 누적수익 곡선
  - `results/perf_report.xlsx` :  
    - `daily_returns`(date, **portfolio**, ret, n_holdings, turnover, rebalance_date, **base_year**)  
    - `monthly_returns`(행: GROWTH/PROFIT, 열: YYYY‑MM)  
    - `metrics`(포트별 CAGR/AnnVol/Sharpe/MDD)  
    - `picks`(포트/리밸런스별 종목, score_z, mktcap, **base_year**, 티커 6자리)  
    - `ops`(월별 평균 보유종목/회전율), `meta`(파라미터 요약)

---

## 5) 검증 체크리스트

### 과제 1
- [ ] CSV 컬럼/순서가 요구사항과 일치 (`종목코드 | 종목명 | 최근일 주가 | 주가 상승률`)
- [ ] `주가 상승률 ≥ 0.10`이 모두 참, 내림차순 정렬 유지
- [ ] (`--with-vol` 사용 시) **`vol_t-2 < vol_t-1 < vol_t`** 모두 참

### 과제 2
- [ ] `metrics` 시트가 **GROWTH/PROFIT 두 행**
- [ ] `daily_returns`에 **portfolio / base_year** 컬럼이 존재
- [ ] `turnover`는 (portfolio, rebalance_date)마다 **한 번만 비영(非0)**  
- [ ] `monthly_returns`는 **행 2개**, `picks`는 티커 **6자리**

---

## 6) 가정 및 한계
- 대부분 기업의 **12월 결산**을 가정하고 **4개월 레이그**를 적용(보수적 설정).
- 동일가중, 왕복 10bp 거래비용 가정. 세금/슬리피지는 미반영.
- PyKRX API 기준으로 **가장 최근 영업일** 데이터를 사용하므로 장중 호출 시 당일 데이터가 변동될 수 있습니다.

---

## 7) 라이선스/면책
- 본 코드는 **학습용** 예제로 제공되며, 투자 의사결정 및 그 결과에 대한 책임은 사용자에게 있습니다.