"""构建评论文本的 TF-IDF 特征矩阵与向量化转换器。

输入：data/text/comments_segmented.csv（分词结果）
输出：data/text/tfidf_matrix.npz       特征矩阵（稀疏格式保存）
      data/text/tfidf_vocabulary.csv   词表及每个词的 IDF
      data/text/tfidf_vectorizer.joblib 训练好的转换器（供后续情感分类转换新文本）

用法（在项目根目录运行）：
    python ml/build_tfidf.py
"""
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.sparse import load_npz, save_npz
from sklearn.feature_extraction.text import TfidfVectorizer

BASE_DIR = Path(__file__).resolve().parent.parent
TEXT_DIR = BASE_DIR / "data" / "text"


def build_tfidf(min_df: int = 2):
    """拟合 TF-IDF 转换器并保存稀疏矩阵、词表与转换器文件。"""
    df = pd.read_csv(TEXT_DIR / "comments_segmented.csv", dtype={"symbol": str})
    print(f"评论：{len(df)} 条，股票：{df['symbol'].nunique()} 只")

    vectorizer = TfidfVectorizer(token_pattern=r"\S+", min_df=min_df)
    matrix = vectorizer.fit_transform(df["segmented"].fillna(""))
    words = vectorizer.get_feature_names_out()
    density = matrix.nnz / (matrix.shape[0] * matrix.shape[1])
    print(f"特征矩阵形状：{matrix.shape}，非零元素 {matrix.nnz} 个（占比 {density:.1%}）")

    top = pd.Series(np.asarray(matrix.mean(axis=0)).ravel(), index=words).sort_values(ascending=False)
    print("\n全体评论平均权重最高的 15 个词：")
    print(top.head(15).round(3).to_string())

    save_npz(TEXT_DIR / "tfidf_matrix.npz", matrix)
    pd.DataFrame({"word": words, "idf": vectorizer.idf_.round(4)}).to_csv(
        TEXT_DIR / "tfidf_vocabulary.csv", index=False, encoding="utf-8-sig"
    )
    joblib.dump(vectorizer, TEXT_DIR / "tfidf_vectorizer.joblib")
    print("\n已保存 tfidf_matrix.npz、tfidf_vocabulary.csv、tfidf_vectorizer.joblib")

    loaded = load_npz(TEXT_DIR / "tfidf_matrix.npz")
    print(f"读回核对：{loaded.shape}，与原矩阵一致：{(loaded != matrix).nnz == 0}")
    return matrix, vectorizer


def main() -> int:
    build_tfidf()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
