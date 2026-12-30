"""第 5 课时：TF-IDF——在词袋的基础上，给“有区分度的词”更高的权重

用法（在项目根目录运行）：
    python ml/tfidf_demo.py
"""
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer

docs = [
    "贵州茅台 三季报 超预期",
    "贵州茅台 回购 股份",
    "招商银行 三季报 稳健",
    "回购 股份 注销",
]
PATTERN = r"\S+"      # 按空格切开已经分好的词

# ---------- 1) 词频 TF：某条文本中，某个词出现的次数 ----------
counter = CountVectorizer(token_pattern=PATTERN)
count = counter.fit_transform(docs).toarray()
words = counter.get_feature_names_out()

# ---------- 2) 逆文档频率 IDF：log(文档总数 / 含有该词的文档数) ----------
n_docs = len(docs)
df_of_word = (count > 0).sum(axis=0)          # 每个词出现在几条文本里
idf = np.log(n_docs / df_of_word)
print("词表：", words.tolist())
print("每个词出现在几条文本里：", dict(zip(words, df_of_word.tolist())))
print("手算的 IDF：", dict(zip(words, idf.round(4).tolist())))

# ---------- 3) scikit-learn 的 TF-IDF ----------
# 它的公式多了“平滑”：分母和分子都加 1，最后整体再加 1，避免除以 0
smooth = np.log((1 + n_docs) / (1 + df_of_word)) + 1
print("按平滑公式手算：", dict(zip(words, smooth.round(4).tolist())))
vec = TfidfVectorizer(token_pattern=PATTERN)
tfidf = vec.fit_transform(docs).toarray()
print("scikit-learn 计算的 IDF：", dict(zip(words, vec.idf_.round(4).tolist())))
table = pd.DataFrame(tfidf.round(3), columns=words, index=[f"第{i + 1}条" for i in range(len(docs))])
print(table.to_string())
print("\n每条文本的向量长度：", np.linalg.norm(tfidf, axis=1).round(3).tolist())

# ---------- 4) 对比：每条文本中权重最大的词 ----------
for i in range(len(docs)):
    top = pd.Series(tfidf[i], index=words).sort_values(ascending=False)
    top = top[top > 0]
    print(f"第{i + 1}条权重最高的词：{top.head(3).round(3).to_dict()}")
