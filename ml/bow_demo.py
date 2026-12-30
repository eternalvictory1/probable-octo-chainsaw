"""第 4 课时：词袋模型——用 4 条短句看清“文本怎么变成数字”

用法（在项目根目录运行）：
    python ml/bow_demo.py
"""
import pandas as pd
from sklearn.feature_extraction.text import CountVectorizer

# 已经分好词的 4 条短句（词语之间用空格隔开）
docs = [
    "贵州茅台 三季报 超预期",
    "贵州茅台 回购 股份",
    "招商银行 三季报 稳健",
    "回购 股份 注销",
]

# ---------- 1) 默认设置不能直接用于中文分词结果 ----------
# 分好词的文本只需要按空格切开：\S+ 表示“连续的非空白字符”，也就是空格之间的内容
# （默认规则要求一个词至少有 2 个字符，单个汉字会被丢掉，所以不能直接用默认值）
vec = CountVectorizer(token_pattern=r"\S+")
X = vec.fit_transform(docs)
words = vec.get_feature_names_out()
print(f"词表（{len(words)} 个词）：{words.tolist()}")
print(f"矩阵的形状：{X.shape}   ← (文档数, 词表大小)")
table = pd.DataFrame(X.toarray(), columns=words, index=[f"第{i + 1}条" for i in range(len(docs))])
print(table.to_string())

# ---------- 2) 矩阵里大部分是 0：稀疏矩阵 ----------
print(f"\n矩阵类型：{type(X).__name__}")
print(f"一共 {X.shape[0] * X.shape[1]} 个数，其中不是 0 的有 {X.nnz} 个")
print(f"只保存不是 0 的数：{X.data.nbytes} 字节；全部保存：{X.toarray().nbytes} 字节")

# ---------- 3) 用 min_df 去掉只出现过 1 次的词 ----------
vec2 = CountVectorizer(token_pattern=r"\S+", min_df=2)
X2 = vec2.fit_transform(docs)
print(f"\nmin_df=2 时的词表：{vec2.get_feature_names_out().tolist()}")
print(f"矩阵的形状：{X2.shape}")

# ---------- 4) 新的文本只能用 transform，而且只能用到词表里已有的词 ----------
new = vec.transform(["贵州茅台 分红", "比亚迪 发布 新车"])
print("\n两条新文本：'贵州茅台 分红'、'比亚迪 发布 新车'")
print(new.toarray())
print("不在词表里的词（分红、比亚迪、发布、新车）被直接忽略")
