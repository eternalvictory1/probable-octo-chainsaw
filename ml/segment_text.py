"""文本分词与去停用词模块（支持命令行批处理与后端/建模模块安全导入）。

输入：data/text/stock_comments.csv（原始评论）
      data/text/stopwords.txt（停用词表）、data/text/user_dict.txt（自定义金融词库）
输出：data/text/comments_segmented.csv（每条评论一行，segmented 列用空格隔开词语）

用法（在项目根目录运行）：
    python ml/segment_text.py
"""
from pathlib import Path

import jieba
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
TEXT_DIR = BASE_DIR / "data" / "text"

_STOPWORDS: set[str] | None = None
_DICT_LOADED = False


def load_stopwords(path: Path | None = None) -> set[str]:
    """读取停用词表（跳过空行与 # 注释行）。"""
    target = path or (TEXT_DIR / "stopwords.txt")
    with open(target, encoding="utf-8") as file:
        return {line.strip() for line in file if line.strip() and not line.startswith("#")}


def _ensure_ready() -> set[str]:
    """首次分词时按需加载停用词表与自定义金融词库，避免模块导入阶段产生副作用。"""
    global _STOPWORDS, _DICT_LOADED
    if _STOPWORDS is None:
        _STOPWORDS = load_stopwords()
    if not _DICT_LOADED:
        user_dict = TEXT_DIR / "user_dict.txt"
        if user_dict.exists():
            with open(user_dict, "rb") as dict_file:
                jieba.load_userdict(dict_file)
        _DICT_LOADED = True
    return _STOPWORDS


def tokenize(text: str) -> list[str]:
    """分词并过滤停用词、标点、空白和纯数字。"""
    stopwords = _ensure_ready()
    return [
        w for w in jieba.lcut(str(text))
        if w not in stopwords and w.strip() and any(c.isalnum() for c in w) and not w.isdigit()
    ]


def main() -> int:
    stopwords = _ensure_ready()
    df = pd.read_csv(TEXT_DIR / "stock_comments.csv", dtype={"symbol": str})
    print(f"评论：{len(df)} 条，停用词：{len(stopwords)} 个")

    df["tokens"] = df["content"].map(tokenize)
    df["n_words"] = df["tokens"].map(len)
    top = pd.Series([w for words in df["tokens"] for w in words]).value_counts()
    print("去掉停用词后出现最多的 15 个词：", top.head(15).to_dict())
    print(f"每条评论平均 {df['n_words'].mean():.1f} 个词，最少 {df['n_words'].min()} 个，最多 {df['n_words'].max()} 个")

    empty = df["n_words"] == 0
    print(f"分词后为空的评论：{int(empty.sum())} 条")

    df["segmented"] = df["tokens"].map(" ".join)
    out_path = TEXT_DIR / "comments_segmented.csv"
    df[["id", "symbol", "date", "segmented"]].to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"已保存 {out_path.relative_to(BASE_DIR)}：{len(df)} 行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
