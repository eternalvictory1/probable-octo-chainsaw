# 2027-01-01 模型与 MySQL 快照

两个库的最新行情均截至 2026-12-30。快照供空环境恢复使用，拉取代码不会覆盖本地数据库和模型。

## 恢复数据库

在独立的 MySQL 8 空实例中操作。先解压两个 ZIP，在解压目录运行 `mysql --default-character-set=utf8mb4 -u root -p`，登录后执行以下命令。若已有同名库，请先停止，换用空实例。脚本没有删表或覆盖逻辑。

```sql
CREATE DATABASE stock DEFAULT CHARACTER SET utf8mb4;
USE stock;
SOURCE stock.sql
CREATE DATABASE stock_ml_history DEFAULT CHARACTER SET utf8mb4;
USE stock_ml_history;
SOURCE stock_ml_history.sql
```

通过本机环境变量 `DB_URL` 和 `ML_DB_URL` 配置连接。快照不含账户、浏览时间或刷新日志内容。

| 文件 | 内容 |
| --- | --- |
| `stock.sql.zip` | Web 库，6 只股票、720 条日线，新闻缓存和新闻归档各 90 条。线上预测表为空 |
| `stock_ml_history.sql.zip` | 独立历史库，100 只股票、72,550 条日线 |

## 恢复模型

仅从可信来源加载 joblib 文件。请在启动 Web 服务前，根据需要将本目录下的文件复制到项目根目录下的同名相对路径。已有同名文件时先备份。

- `data/model/` 包含线上趋势模型和原始版本归档。请一起复制，保留首次登记时间。
- `data/ml/2026-12-30/` 包含独立实验模型、数据摘要、选模锁定记录和已有评估结果。该批次独立测试已完成，勿重新评估或用于调参。快照不含逐股原始文件及中间实验产物。
- 复盘助手的语言模型由 Ollama 管理，运行 `ollama pull qwen2.5:3b` 获取。
