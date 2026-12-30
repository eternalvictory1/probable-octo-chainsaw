"""第 3 课时：给全部评论分词、去掉停用词，保存分词结果

输入：data/text/stock_comments.csv（原始评论，120 条）
      data/text/stopwords.txt（停用词表）、data/text/user_dict.txt（自定义词库）
输出：data/text/comments_segmented.csv（每条评论一行，“分词结果”一列用空格隔开词语）
用法（在项目根目录运行）：
    python ml/segment_text.py
"""
import sys
from pathlib import Path

import jieba
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

TEXT_DIR = BASE_DIR / "data" / "text"

# ---------- 1) 读取停用词表和自定义词库 ----------
STOPWORDS = {
    line.strip()
    for line in open(TEXT_DIR / "stopwords.txt", encoding="utf-8")
    if line.strip() and not line.startswith("#")
}
jieba.load_userdict(str(TEXT_DIR / "user_dict.txt"))

df = pd.read_csv(TEXT_DIR / "stock_comments.csv", dtype={"symbol": str})
print(f"评论：{len(df)} 条，停用词：{len(STOPWORDS)} 个")


# ---------- 2) 不去停用词时，出现最多的“词”是什么 ----------
def raw_words(text):
    return jieba.lcut(text)                     # 只分词，不过滤


top = pd.Series([w for text in df["content"] for w in raw_words(text)]).value_counts()
print("\n不去停用词时出现最多的 15 个：", top.head(15).to_dict())


# ---------- 3) 分词 + 过滤 ----------
def tokenize(text):
    """分词，并去掉停用词、标点、空白和纯数字（价格、数量每条评论都不同，对区分文本没有帮助）"""
    return [w for w in jieba.lcut(text)
            if w not in STOPWORDS and w.strip() and any(c.isalnum() for c in w) and not w.isdigit()]


df["tokens"] = df["content"].map(tokenize)
df["n_words"] = df["tokens"].map(len)
top = pd.Series([w for words in df["tokens"] for w in words]).value_counts()
print("去掉停用词后出现最多的 15 个：", top.head(15).to_dict())

# ---------- 4) 检查结果 ----------
print(f"\n每条评论平均 {df['n_words'].mean():.1f} 个词，最少 {df['n_words'].min()} 个，最多 {df['n_words'].max()} 个")
empty = df["n_words"] == 0
print(f"分词后一个词都不剩的评论：{empty.sum()} 条（这些行在特征矩阵里会全是 0）")
if empty.any():
    print(df.loc[empty, ["id", "content"]].to_string(index=False))
print("\n前 5 条：")
for content, tokens in df[["content", "tokens"]].head(5).itertuples(index=False):
    print(f"  {content}\n    → {' '.join(tokens)}")

# ---------- 5) 保存：词语之间用空格连接，下一节课直接交给 scikit-learn ----------
df["segmented"] = df["tokens"].map(" ".join)
df[["id", "symbol", "date", "segmented"]].to_csv(
    TEXT_DIR / "comments_segmented.csv", index=False, encoding="utf-8-sig"
)
print(f"\n已保存 data/text/comments_segmented.csv：{len(df)} 行")
