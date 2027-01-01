"""收盘快照上的只读工具。所有可展示语句都绑定到已核对的字段。"""
from datetime import date, datetime, time, timedelta
from math import isfinite

from ml.news_archive import SHANGHAI
from ml.review import safe_link


def validate(data, mode="current"):
    day = date.fromisoformat(data["as_of"])
    end = datetime.combine(day, time(15), SHANGHAI)
    news = data["sentiment"]
    start = datetime.fromisoformat(news["start"])
    if data.get("mode", mode) != mode:
        raise ValueError("证据来源与问答模式不符")
    if mode == "latest":
        at = datetime.fromisoformat(data["analysis_at"])
        if not end <= at <= datetime.now(SHANGHAI) or start != at - timedelta(days=7):
            raise ValueError("最新分析时间无效")
        end = at
    if (datetime.fromisoformat(news["cutoff"]) != end or start >= end
            or news["total"] != len(news["items"])
            or any(not start <= datetime.fromisoformat(n["published_at"]) < end for n in news["items"])):
        raise ValueError("新闻越过复盘窗口")
    boundary = end.date() + timedelta(days=int(mode == "latest" and end.hour >= 15))
    for metrics in (data["history"], data.get("stock_history")):
        if metrics and date.fromisoformat(metrics["through"]) >= boundary:
            raise ValueError("回测结果越过截止日")


def quote(d):
    x = d["market"]
    yield "close", f"收盘价 {x['close']:.2f} 元，当日涨跌幅 {x['change_pct']:+.2f}%。"
    if "return_5d" in x:
        yield "returns", f"近 5 个交易日累计 {x['return_5d']:+.2f}%，近 10 日累计 {x['return_10d']:+.2f}%。"
    if "excess_5d" in x:
        yield "peers", (f"沪深 300 近 5 日涨跌幅 {x['hs300_5d']:+.2f}%。个股近 5 日相对指数"
                        f" {x['excess_5d']:+.2f} 个百分点，相对池内同行均值 {x['vs_peer_5d']:+.2f} 个百分点。")


def indicators(d):
    x = d["market"]
    if "rsi_6" not in x:
        yield "missing", "有效日线不足，无法核对完整的技术指标。"
        return
    yield "averages", (f"收盘价相对 5、10、20 日均线分别为 {x['ma5_bias']:+.2f}%、"
                       f"{x['ma10_bias']:+.2f}%、{x['ma20_bias']:+.2f}%。正值表示收盘价高于相应均线。")
    yield "volume", (f"成交量为近 5 日均量的 {x['volume_ratio']:.2f} 倍，"
                     f"近 5 日涨跌幅的标准差为 {x['volatility_5']:.2f} 个百分点。")
    rsi = x["rsi_6"]
    zone = "超买" if rsi >= 70 else "超卖" if rsi <= 30 else "中性"
    yield "rsi", (f"RSI(6) 为 {rsi:.1f}，处于{zone}区间。它比较近 6 日的上涨和下跌幅度，"
                  "不能单独确认反转。")


def trend(d):
    t = d["technical"]
    if not t["available"]:
        yield "no_model", t.get("message", "") + "无法给出次日概率。"
        return
    yield "forecast", (f"{t['model']} 估算次日偏强概率为 {t['up_probability']:.1f}%，判断为{t['signal']}。"
                       "原始概率达到 55% 为偏强，不高于 45% 为偏弱，其余为震荡中性。")
    yield "attribution", "模型综合量价特征。现有快照没有单个特征的贡献值，无法断言某项指标导致了预测。"


def sentiment(d):
    s = d["sentiment"]
    latest = d.get("mode") == "latest"
    if not s["total"]:
        window = "最近七天的缓存中" if latest else "收盘前的窗口中"
        yield "no_news", window + "没有符合时间要求的新闻，不能据此判断情绪中性。"
        return
    c = s["counts"]
    until = s["cutoff"][:16].replace("T", " ") + "（含已采集的盘后资讯）" if latest else "复盘日 15:00 前"
    yield "mood", (f"从 {s['start'][:16].replace('T', ' ')} 到{until}，{s['total']} 条标题中"
                   f"利好 {c['利好']} 条、中性 {c['中性']} 条、利空 {c['利空']} 条。"
                   f"情绪指数为 {s['score']:.1f}，整体{s['summary']}。")
    yield "method", "情绪指数等于 50 加上标题平均词典分数乘以 50。它描述标题措辞，不表示上涨概率。"


def events(d):
    items = d["sentiment"]["items"]
    count = sum(bool(n["topics"]) for n in items)
    yield "topics", (f"窗口内 {count} 条标题命中事件话题。标题可能涉及多家公司，计划和预告需核实进展。"
                     if count else "窗口内未识别到有明确事件话题的标题，不能推断期间没有事件。")
    for i, n in enumerate(items, 1):
        topics = "、".join(n["topics"]) or "其他资讯"
        note = "，需核实进展" if n["qualified"] else ""
        stamp = n["published_at"][:19].replace("T", " ")
        yield f"N{i}", f"新闻 {i} · {stamp} · {topics} · {n['sentiment']}{note}。原题《{n['title']}》"


def backtest(d):
    h = d["history"]
    if h is None:
        if d.get("mode") in ("latest", "history"):
            yield "no_history", "该模型版本还没有可用的线上核验样本，暂时不能计算真实胜率。选模评估不可替代线上成绩。"
            return
        reason = d["technical"].get("message") or "此前没有已兑现且可核验的同模型预测。"
        yield "no_history", (f"截至复盘日尚无可核验的同模型历史表现。{reason}"
                             "无法判断胜率是否可靠，缺失不代表胜率为 0%。")
        return
    baseline = h["baseline_accuracy"]
    comparison = "" if baseline is None else (f"，多数类基线 {baseline:.2%}，"
                                               f"差值 {(h['accuracy']-baseline)*100:+.2f} 个百分点")
    yield "accuracy", (f"{h['scope']}，截至 {h['through']} 共 {h['samples']:,} 条，"
                       f"全量准确率 {h['accuracy']:.2%}{comparison}。")
    rate = h["signal_accuracy"]
    win = f"{rate:.2%}" if rate is not None and isfinite(rate) else "暂无可用统计"
    yield "signals", (f"明确信号有 {h['signal_samples']:,} 条，覆盖率 {h['coverage']:.2%}，"
                      f"信号胜率为{win}。胜率只在明确判断涨跌的样本上统计，不代表本股这一次的概率。")
    if h.get("online"):
        stock = d.get("stock_history")
        info = f"本股有 {stock['samples']} 条已核验记录，准确率 {stock['accuracy']:.2%}。" if stock else "本股暂无已核验样本。"
        yield "validation", info + "只统计预测之后已核验的记录，未扣交易成本，样本过少时胜率容易波动。"
    else:
        yield "validation", "这些数据已用于开发或选模，不能当作全新独立测试成绩，也没有扣除交易成本。"


def compare(d):
    t, s = d["technical"], d["sentiment"]
    if not t["available"] or not s["total"]:
        yield "insufficient", "技术预测或新闻依据缺失，无法判断两者是否同向。"
        return
    window = "最新窗口内的" if d.get("mode") == "latest" else "收盘前的"
    yield "agreement", (f"{d['verdict']}。技术模型对次日的判断为{t['signal']}（偏强概率 {t['up_probability']:.1f}%），"
                        f"{window} {s['total']} 条标题整体{s['summary']}（情绪指数 {s['score']:.1f}）。")
    yield "meaning", "标题情绪描述近期消息，技术模型估算次日方向，两者时间尺度不同。没有用新闻分数调整技术概率。"
    momentum = d["market"].get("return_5d")
    if momentum is not None and ((t["signal"] == "偏弱" and momentum > 0) or
                                 (t["signal"] == "偏强" and momentum < 0)):
        yield "divergence", (f"近 5 日价格累计 {momentum:+.2f}%，与模型给出的次日方向相反。"
                             "这只能说明近期走势与预测有分歧，不能据此确认拐点或把变化归因于某条新闻。")


TOOLS = {
    "quote": ("行情", "收盘价、涨跌幅、与大盘和同行对比", quote),
    "indicators": ("技术指标", "均线、量比、波动率、RSI 数值及解释", indicators),
    "trend": ("技术预测", "次日偏强概率、方向与判断阈值", trend),
    "sentiment": ("新闻情绪", "新闻数量、利好利空比例、情绪指数和算法", sentiment),
    "events": ("新闻原文", "重要事件、具体标题、时间、出处、哪条新闻", events),
    "backtest": ("历史回测", "历史准确率、胜率、信号覆盖率、可信度、基线", backtest),
    "compare": ("交叉分析", "为什么技术与情绪有分歧或一致、如何解读", compare),
}
REPORT = ("quote", "trend", "indicators", "sentiment", "events", "compare", "backtest")


def call_tool(name, data):
    """工具接收固定范围的快照，模型无权传入日期、股票、SQL 或文件路径。"""
    title, _, reader = TOOLS[name]
    rows = {}
    for key, text in reader(data):
        ref = dict(id=key, source=title, text=text)
        if key.startswith("N"):
            item = data["sentiment"]["items"][int(key[1:])-1]
            ref["url"] = safe_link(item["url"])
            ref["published_at"] = item["published_at"]
        rows[key] = ref
    return rows
