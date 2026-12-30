"""第 6 课时：构建全部评论的 TF-IDF 特征矩阵

输入：data/text/comments_segmented.csv（第 3 课时的分词结果）
输出：data/text/tfidf_matrix.npz       特征矩阵（稀疏格式保存）
      data/text/tfidf_vocabulary.csv   词表及每个词的 IDF
      data/text/tfidf_vectorizer.joblib 训练好的转换器（明天用它转换新的文本）

说明：只设置了 min_df=2，没有设置 max_features。min_df=2 之后还剩 135 个词，数量不多；
      如果再限制为最多 100 个词，会丢掉“龙头”“风险”“预期”等 35 个有意义的词，所以不限制。
用法（在项目根目录运行）：
    python ml/build_tfidf.py
"""
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.sparse import load_npz, save_npz
from sklearn.feature_extraction.text import TfidfVectorizer

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

TEXT_DIR = BASE_DIR / "data" / "text"

# ---------- 1) 准备数据：一列文本（已经分词），以及每条评论对应的股票 ----------
df = pd.read_csv(TEXT_DIR / "comments_segmented.csv", dtype={"symbol": str})
print(f"评论：{len(df)} 条，股票：{df['symbol'].nunique()} 只")

# ---------- 2) 建模并 fit：创建转换器，用它学习词表和 IDF ----------
vectorizer = TfidfVectorizer(
    token_pattern=r"\S+",            # 按空格切开分好的词
    min_df=2,                        # 只在 1 条评论中出现过的词不要（错别字、数字等）
)
X = vectorizer.fit_transform(df["segmented"])         # fit：学习词表；transform：把每条评论变成向量
words = vectorizer.get_feature_names_out()
print(f"特征矩阵的形状：{X.shape}   ← ({X.shape[0]} 条评论, {X.shape[1]} 个词)")
print(f"不是 0 的数有 {X.nnz} 个，占全部的 {X.nnz / (X.shape[0] * X.shape[1]):.1%}")

# ---------- 3) 看看矩阵里有什么 ----------
dense = pd.DataFrame(X.toarray(), columns=words)
top = pd.Series(np.asarray(X.mean(axis=0)).ravel(), index=words).sort_values(ascending=False)
print("\n全体评论中平均权重最高的 15 个词：")
print(top.head(15).round(3).to_string())

print("\n每只股票的评论中权重最高的 5 个词：")
for symbol, group in df.groupby("symbol"):
    part = dense.loc[group.index]
    top5 = part.mean().sort_values(ascending=False).head(5)
    print(f"  {symbol}：{'、'.join(top5.index)}")

print("\n第 1 条评论及其权重最高的 5 个词：")
row = dense.iloc[0]
print(f"  {df.loc[0, 'segmented']}")
print(f"  {row[row > 0].sort_values(ascending=False).head(5).round(3).to_dict()}")

# ---------- 4) 保存：矩阵、词表、转换器 ----------
save_npz(TEXT_DIR / "tfidf_matrix.npz", X)
pd.DataFrame({"word": words, "idf": vectorizer.idf_.round(4)}).to_csv(
    TEXT_DIR / "tfidf_vocabulary.csv", index=False, encoding="utf-8-sig"
)
joblib.dump(vectorizer, TEXT_DIR / "tfidf_vectorizer.joblib")
print("\n已保存 tfidf_matrix.npz、tfidf_vocabulary.csv、tfidf_vectorizer.joblib")

# ---------- 5) 读回来核对，并用保存的转换器转换一条新评论 ----------
loaded = load_npz(TEXT_DIR / "tfidf_matrix.npz")
print(f"读回的矩阵形状：{loaded.shape}，与原矩阵相同：{(loaded != X).nnz == 0}")
vec = joblib.load(TEXT_DIR / "tfidf_vectorizer.joblib")
new = vec.transform(["宁德时代 三季报 超预期"])
print(f"新评论转换后的向量形状：{new.shape}，不是 0 的数：{new.nnz} 个")
