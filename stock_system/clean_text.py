import os

import pandas as pd


def to_halfwidth(s):
    """全角字符转半角：同一个字符的全角编号比半角大 65248"""
    return "".join(
        chr(ord(ch) - 65248) if 0xFF01 <= ord(ch) <= 0xFF5E else ch
        for ch in s
    )


# dtype=str：所有列都按文字读入。股票代码开头的 0 必须保留，不能被当成数字
try:
    df = pd.read_csv("data/raw/stock_list_raw.csv", encoding="utf-8", dtype=str)
except UnicodeDecodeError:
    df = pd.read_csv("data/raw/stock_list_raw.csv", encoding="gbk", dtype=str)
print("读入", len(df), "行")

# 1) 列名改成英文（与数据库的字段名一致）
df = df.rename(columns={"股票名称": "name", "股票代码": "symbol", "所属行业": "industry"})
df = df.drop(columns=["序号"], errors="ignore")  # 用不上的列删掉

# 2) 去空白 + 全角转半角
for col in ["name", "symbol", "industry"]:
    df[col] = df[col].map(
        lambda x: to_halfwidth(x).strip() if isinstance(x, str) else x
    )

# 3) 字段拆分：名称里带着代码的，把代码拆出来，补到空的代码列上；再把名称里的括号去掉
code_in_name = df["name"].str.extract(r"\((\d{6})\)")[0]  # 括号在上一步已转成半角
df["symbol"] = df["symbol"].fillna(code_in_name)
df["name"] = df["name"].str.replace(r"\(\d{6}\)", "", regex=True).str.strip()

# 4) 统一股票代码：英文字母转小写，去掉市场前缀，只留 6 位
df["symbol"] = df["symbol"].str.lower().str.replace(r"^(sh|sz|bj)", "", regex=True)

# 5) 行业去标点：按标点拆开，取第一个
df["industry"] = df["industry"].str.split(r"[、，,/;；]", regex=True).str[0].str.strip()

# 6) 去重 + 检查
df = df.drop_duplicates(subset=["symbol"]).reset_index(drop=True)
print("股票代码不是 6 位数字的行：", (~df["symbol"].str.fullmatch(r"\d{6}")).sum())
print("还有空值的行：", df.isna().any(axis=1).sum())

os.makedirs("data/clean", exist_ok=True)
df.to_csv("data/clean/stocks_clean.csv", index=False, encoding="utf-8")
print(f"\n已保存 data/clean/stocks_clean.csv：{len(df)} 行")
print(df)
