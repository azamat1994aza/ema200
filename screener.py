"""
Daily EMA200-touch screener for S&P 500 stocks.

For every S&P 500 constituent it pulls ~1 year of daily bars from Yahoo Finance,
computes EMA(200) and RSI(14, Wilder), and keeps the tickers where:

    |close - EMA200| / EMA200 <= PROXIMITY   (default 1%)
    RSI(14) < RSI_MAX                         (default 50)

The resulting list is sent to Telegram via the Bot API.

Environment variables:
    TG_TOKEN   - Telegram bot token            (required)
    TG_CHAT    - Telegram chat id              (required)
    PROXIMITY  - max distance to EMA200, ratio (optional, default 0.01)
    RSI_MAX    - RSI upper bound               (optional, default 50)
    RSI_FILTER - "1"/"0" toggle RSI filter     (optional, default 1)
"""

import io
import os
import sys
import time
import json
import urllib.request
import urllib.error

import pandas as pd

PROXIMITY = float(os.environ.get("PROXIMITY", "0.01"))
RSI_MAX = float(os.environ.get("RSI_MAX", "50"))
RSI_FILTER = os.environ.get("RSI_FILTER", "1") == "1"
TG_TOKEN = os.environ.get("TG_TOKEN", "")
TG_CHAT = os.environ.get("TG_CHAT", "")

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) screener/1.0"}
CONSTITUENTS_URL = (
    "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/"
    "main/data/constituents.csv"
)


def http_get(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers=headers or UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def get_sp500_tickers():
    raw = http_get(CONSTITUENTS_URL).decode("utf-8")
    df = pd.read_csv(io.StringIO(raw))
    tickers = [t.replace(".", "-") for t in df["Symbol"].astype(str)]
    return sorted(set(tickers))


def _from_yahoo(host, ticker):
    # 2 years of history so the EMA200 seed has time to converge.
    url = (
        f"https://{host}/v8/finance/chart/{ticker}"
        f"?range=2y&interval=1d"
    )
    data = json.loads(http_get(url))
    result = data["chart"]["result"][0]
    closes = result["indicators"]["quote"][0]["close"]
    return pd.Series(closes, dtype="float64").dropna()


def fetch_daily_closes(ticker, retries=4):
    hosts = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
    for attempt in range(retries):
        for host in hosts:
            try:
                series = _from_yahoo(host, ticker)
                if len(series) >= 250:
                    return series
            except (urllib.error.HTTPError, urllib.error.URLError,
                    KeyError, TypeError, ValueError):
                pass
        time.sleep(2.0 * (attempt + 1))
    return None


def ema_tv(series, length):
    """EMA seeded with the SMA of the first `length` values (TradingView's ta.ema)."""
    values = series.to_numpy(dtype="float64")
    if len(values) < length:
        return float("nan")
    alpha = 2.0 / (length + 1.0)
    ema = values[:length].mean()
    for price in values[length:]:
        ema = alpha * price + (1.0 - alpha) * ema
    return float(ema)


def rsi_wilder(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


def analyse(ticker):
    closes = fetch_daily_closes(ticker)
    if closes is None:
        return None
    ema200 = ema_tv(closes, 200)
    rsi = rsi_wilder(closes).iloc[-1]
    close = closes.iloc[-1]
    if ema200 <= 0 or pd.isna(ema200) or pd.isna(rsi):
        return None
    dist = (close - ema200) / ema200
    if abs(dist) > PROXIMITY:
        return None
    if RSI_FILTER and rsi >= RSI_MAX:
        return None
    return {
        "ticker": ticker,
        "close": round(float(close), 2),
        "ema200": round(float(ema200), 2),
        "dist_pct": round(float(dist) * 100, 2),
        "rsi": round(float(rsi), 1),
    }


def send_telegram(text):
    if not TG_TOKEN or not TG_CHAT:
        print("TG_TOKEN / TG_CHAT not set, printing instead:\n")
        print(text)
        return
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    payload = json.dumps(
        {"chat_id": TG_CHAT, "text": text, "disable_web_page_preview": True}
    ).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        print("telegram:", resp.status)


def main():
    tickers = get_sp500_tickers()
    print(f"Scanning {len(tickers)} tickers...")
    hits = []
    for i, t in enumerate(tickers, 1):
        row = analyse(t)
        if row:
            hits.append(row)
        if i % 50 == 0:
            print(f"  {i}/{len(tickers)}")
        time.sleep(0.15)

    hits.sort(key=lambda r: abs(r["dist_pct"]))
    today = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
    rsi_note = f", RSI(14)<{RSI_MAX:g}" if RSI_FILTER else ""
    header = (
        f"EMA200 touch — S&P 500 — {today}\n"
        f"Filter: |price−EMA200| ≤ {PROXIMITY*100:g}% (1D){rsi_note}\n"
        f"Matches: {len(hits)}\n"
    )
    if not hits:
        send_telegram(header + "\nNo tickers matched today.")
        return

    lines = [
        f"{r['ticker']:<6} {r['close']:>9} | EMA200 {r['ema200']:>9} | "
        f"{r['dist_pct']:+.2f}% | RSI {r['rsi']:.1f}"
        for r in hits
    ]
    # Telegram hard limit is 4096 chars per message; chunk if needed.
    body = header + "\n" + "\n".join(lines)
    if len(body) <= 4000:
        send_telegram(body)
    else:
        send_telegram(header)
        chunk = []
        size = 0
        for ln in lines:
            if size + len(ln) + 1 > 3800:
                send_telegram("\n".join(chunk))
                chunk, size = [], 0
            chunk.append(ln)
            size += len(ln) + 1
        if chunk:
            send_telegram("\n".join(chunk))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - surface any failure to the logs
        print("FATAL:", exc, file=sys.stderr)
        sys.exit(1)
