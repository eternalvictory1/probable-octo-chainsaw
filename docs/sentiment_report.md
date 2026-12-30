# 文本情感分析评估报告

- 离线基准数据集：`data/text/comments_labeled.csv`（共 120 条，分层划分训练 90 条 / 测试 30 条）
- 标签分布：正面（`positive`）61 条、中性（`neutral`）25 条、负面（`negative`）34 条
- 特征优化：按第六天讲义提示，情感建模阶段剔除股票名称等实体干扰词，并在规则法中保留否定词以支持极性翻转

## 1. 测试集方法对比（规则法 vs 机器学习模型）

| 方法 | 测试集准确率（Accuracy） | 宏平均 F1（Macro-F1） | 特点与适用场景 |
| :--- | :---: | :---: | :--- |
| 金融情感词典（规则法） | 83.3% | 0.795 | 零冷启动、全市场通用、可高亮命中关键词（全量 120 条准确率 84.2%） |
| TF-IDF + 朴素贝叶斯（MultinomialNB） | 50.0% | 0.348 | 经典文本基线，训练极快，受限于 120 条小样本词表覆盖率 |
| TF-IDF + 逻辑回归（LogisticRegression） | 56.7% | 0.521 | 线性权重可解释，配合 `class_weight='balanced'` 改善小类召回 |

## 2. 详细分类指标（测试集）

### 金融情感词典（规则法）
```text
precision    recall  f1-score   support

    positive       1.00      0.87      0.93        15
     neutral       0.57      0.67      0.62         6
    negative       0.80      0.89      0.84         9

    accuracy                           0.83        30
   macro avg       0.79      0.81      0.80        30
weighted avg       0.85      0.83      0.84        30
```

### TF-IDF + 朴素贝叶斯（MultinomialNB）
```text
precision    recall  f1-score   support

    positive       0.50      0.80      0.62        15
     neutral       0.00      0.00      0.00         6
    negative       0.60      0.33      0.43         9

    accuracy                           0.50        30
   macro avg       0.37      0.38      0.35        30
weighted avg       0.43      0.50      0.44        30
```

## 3. 在线系统选型结论

1. 离线基准仅含 120 条模拟股评（6 只股票），若将小样本训练出的词表模型直接用于全市场 5,585 只 A 股的实时财经新闻，存在较高未登录词（OOV）风险；
2. 因此在线接口 `GET /api/stocks/{symbol}/sentiment` 采用**实时拉取新浪财经公开个股资讯 + 金融情感词典与否定词翻转引擎 + 6 小时 MySQL 缓存**方案，兼顾全市场覆盖率、实时性与可解释性（每条新闻均可展示命中的利好/利空关键词）；
3. 朴素贝叶斯模型已保存至 `data/text/sentiment_model.joblib`，后续积累足够标注新闻后可无缝切换或融合预测。
