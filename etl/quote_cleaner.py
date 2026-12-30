"""Web 导入与离线 ETL 共用的逐股日线清洗规则，不依赖数据库或行情接口。"""
from decimal import Decimal, InvalidOperation

import pandas as pd

DAYS = 120
PRICES = ["open", "high", "low", "close"]
KEY = ["symbol", "trade_date"]
PRICE_MIN, PRICE_MAX = 0.01, 99_999_999.99
VOLUME_MAX = 2**63 - 1


def read_daily_files(raw_dir):
    """读取日线源文件，股票代码保留前导零，未参与计算的列保留原始精度。"""
    frames = []
    for path in sorted(raw_dir.glob("quotes_*_daily.csv")):
        part = pd.read_csv(path, dtype={"symbol": str, "volume": str})
        if "symbol" not in part:
            part.insert(0, "symbol", path.stem.split("_")[1])
        if "trade_date" not in part:
            part = part.rename(columns={"date": "trade_date"})
        frames.append(part)
    if not frames:
        raise FileNotFoundError(f"{raw_dir} 下未找到日线文件")
    return pd.concat(frames, ignore_index=True)


def parse_volume(value):
    """统一为股，避免浮点数在 BIGINT 上界丢失精度。"""
    value = str(value).strip()
    try:
        number = Decimal(value.removesuffix("万"))
        if not number.is_finite() or not 0 <= number <= VOLUME_MAX:
            return None
        if value.endswith("万"):
            number *= 10000
        if number <= VOLUME_MAX and number == number.to_integral_value():
            return int(number)
    except InvalidOperation:
        pass
    return None


def normalize_keys(raw):
    df = raw.copy()
    if "trade_date" not in df:
        df = df.rename(columns={"date": "trade_date"})
    df["symbol"] = (
        df["symbol"]
        .astype("string")
        .str.strip()
        .str.lower()
        .str.replace(r"^(sh|sz|bj)", "", regex=True)
    )
    df = df[df["symbol"].str.fullmatch(r"[0-9]{6}", na=False)].copy()
    dates = pd.to_datetime(df["trade_date"].astype("string"), format="mixed", errors="coerce")
    df["trade_date"] = dates.dt.strftime("%Y-%m-%d")
    return df.dropna(subset=["trade_date"])


def valid_prices(series):
    values = pd.to_numeric(series, errors="coerce")
    return values.where(values.between(PRICE_MIN, PRICE_MAX)).round(2)


def clean_daily(raw):
    """先按股按日去重排序，再填充、算涨跌幅，最后截取每股最近 120 日。"""
    df = (
        normalize_keys(raw)
        .drop_duplicates(KEY, keep="last")
        .sort_values(KEY)
        .reset_index(drop=True)
    )
    for column in PRICES:
        df[column] = valid_prices(df[column])
    df["volume"] = pd.array([parse_volume(v) for v in df["volume"]], dtype="Int64").fillna(0).astype("int64")

    # 不使用未来价格。首日无有效收盘价且无前值时舍弃该日。
    df["close"] = df.groupby("symbol")["close"].ffill()
    df = df.dropna(subset=["close"]).copy()
    df["open"] = df["open"].fillna(df["close"])
    bounds = df[["open", "close"]]
    df["high"] = df["high"].fillna(bounds.max(axis=1))
    df["low"] = df["low"].fillna(bounds.min(axis=1))

    # 先计算再截窗，保留第 120 个交易日可用的前收盘价。
    changes = df.groupby("symbol")["close"].pct_change(fill_method=None)
    df["change_pct"] = (changes * 100).round(2).fillna(0)
    return df.groupby("symbol").tail(DAYS).reset_index(drop=True)
