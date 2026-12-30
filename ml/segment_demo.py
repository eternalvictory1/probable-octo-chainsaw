"""第 3 课时：jieba 的三种分词模式、自定义词库（用几句话演示）

词库位置按小组项目约定放在 data/text/user_dict.txt。
用法（在项目根目录运行）：
    python ml/segment_demo.py
"""
import sys
from pathlib import Path

import jieba

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

TEXT_DIR = BASE_DIR / "data" / "text"

text = "宁德时代发布麒麟电池，三季报超出预期"

# ---------- 1) 精确模式：最常用，把句子切分成最合理的词语 ----------
print("精确模式：", "/".join(jieba.lcut(text)))

# ---------- 2) 全模式：把所有可能的词语都找出来，会有重叠 ----------
print("全模式：", "/".join(jieba.lcut(text, cut_all=True)))

# ---------- 3) 搜索引擎模式：在精确模式的基础上，把长词再切短 ----------
long = "小明硕士毕业于中国科学院计算所"
print("精确模式：", "/".join(jieba.lcut(long)))
print("搜索引擎模式：", "/".join(jieba.lcut_for_search(long)))

# ---------- 4) 自定义词库：让 jieba 认识专业领域里的词 ----------
sentences = ["从K线看，均线多头排列", "外资今天净卖出宁德时代5亿元", "宁德时代发布麒麟电池"]
print("\n加载自定义词库前：")
for sentence in sentences:
    print(f"  {'/'.join(jieba.lcut(sentence))}   ← {sentence}")

jieba.load_userdict(str(TEXT_DIR / "user_dict.txt"))
print("加载自定义词库后：")
for sentence in sentences:
    print(f"  {'/'.join(jieba.lcut(sentence))}   ← {sentence}")

# ---------- 5) 临时添加一个词 ----------
jieba.add_word("神行超充电池")
print("\n临时添加词语：", "/".join(jieba.lcut("神行超充电池量产")))
