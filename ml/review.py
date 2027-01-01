"""本地规则复盘。标题只用作解释，不能改变技术模型的输出。"""
from collections import Counter
from datetime import datetime
import re
from urllib.parse import urlsplit

from ml.news_archive import SHANGHAI, normalize

TOPICS = {
    "业绩与预告": r"预增|预减|预亏|扭亏|净利|营收|营业收入|业绩|季报|半年报|年报",
    "股东增持": r"增持",
    "股东减持": r"减持",
    "股份回购": r"回购",
    "合同与订单": r"中标|签约|订单|签订.{0,10}合同|重大合同",
    "监管与处罚": r"立案|调查通知书|行政处罚|监管函|警示函|监管调查|罚款|问询函",
    "并购重组": r"并购|收购|重组|吸收合并",
    "产品与技术": r"新品|新产品|发布.{0,8}(?:产品|车型|芯片|模型)|技术突破|量产|获批上市|首发上市",
    "经营风险": r"破产|违约|债务逾期|退市|停产|诉讼|被执行|资产冻结|经营风险",
}
QUALIFIER = re.compile(r"无意|并无|没有|未|否认|澄清|不再|暂无|不涉及|终止|取消|拟|计划|传闻|或将|有望|预计|候选|[?？]")
POLARITY = {"positive": "利好", "negative": "利空", "neutral": "中性"}


def topics(title):
    """标注话题，不将计划、否认、提问等解读为已发生的事实。"""
    text = re.sub(r"[“‘\"]?(?:增持|减持)[”’\"]?评级|评级(?:为|至)?[“‘\"]?(?:增持|减持)", "", title)
    return [name for name, pattern in TOPICS.items() if re.search(pattern, text)]


def safe_link(value):
    try:
        url = urlsplit(value or "")
        host = url.hostname or ""
        if url.scheme in {"http", "https"} and host.endswith((".eastmoney.com", ".sina.com.cn")):
            return value
    except ValueError:
        pass
    return None


def news_evidence(items, start, end):
    """两端均为北京时间。只接受精确到分钟或秒的标题，左闭右开。"""
    seen, news = set(), []
    skipped = 0
    for item in items:
        stamp = item["published_at"] or ""
        if not re.fullmatch(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::\d\d)?(?:\+08:00)?", stamp):
            skipped += 1
            continue
        try:
            published = datetime.fromisoformat(stamp).replace(tzinfo=SHANGHAI)
        except ValueError:
            skipped += 1
            continue
        if not start <= published < end:
            continue
        title = item["title"].strip()
        key = (item.get("trade_date", published.date()), normalize(title))
        if not title or key in seen:
            continue
        seen.add(key)
        score = float(item["score"])
        if not -1 <= score <= 1:
            raise ValueError("新闻分数异常")
        label = "positive" if score > 0 else "negative" if score < 0 else "neutral"
        news.append(dict(title=title, published_at=published.isoformat(), url=safe_link(item["url"]),
                         sentiment=POLARITY[label], score=score, topics=item["topics"] if "topics" in item else topics(title),
                         qualified=bool(QUALIFIER.search(title))))
    news.sort(key=lambda x: x["published_at"], reverse=True)
    counts = Counter(n["sentiment"] for n in news)
    score = round(50 + 50 * sum(n["score"] for n in news) / len(news), 1) if news else None
    mood = "无可用新闻" if not news else "偏多" if score >= 55 else "偏空" if score <= 45 else "中性"
    return dict(start=start.isoformat(), cutoff=end.isoformat(), score=score, summary=mood,
                counts={k: counts[k] for k in POLARITY.values()}, total=len(news), items=news,
                events=sum(bool(n["topics"]) for n in news), missing_time=skipped)


def review(symbol, name, day, technical, sentiment, metrics, source, warnings):
    """将可追溯证据组织为复盘，不预测融合胜率或给出交易指令。"""
    signal = technical.get("signal")
    mood = sentiment["summary"]
    count = sentiment["total"]
    notes = list(warnings)
    if not signal or not count:
        verdict = "证据不足"
        reason = technical.get("message") or "收盘前的有效标题不足，无法核对技术方向。"
    elif signal == "震荡中性" or mood == "中性":
        verdict = "方向不明确"
        reason = f"技术面{signal}，{count} 条标题整体{mood}。至少一方没有明确方向。"
    else:
        agree = (signal == "偏强") == (mood == "偏多")
        verdict = "方向一致" if agree else "方向冲突"
        reason = f"技术面{signal}，{count} 条标题整体{mood}。" + (
            "量价与标题可能反映同一事件，一致不能提高模型给出的概率。" if agree else
            "次日技术预测与近期标题情绪相反。请核对事件发布时间、主体及进展，保留两种判断。")
    if 0 < count < 3:
        notes.append("窗口内标题少于 3 条，个别报道容易左右情绪。")
    if sentiment["missing_time"]:
        notes.append("缺少准确发布时间的标题已排除。")
    if sentiment["counts"]["利好"] and sentiment["counts"]["利空"]:
        notes.append("利好和利空标题同时存在，平均值会掩盖分歧。")
    if count:
        notes.append("词典只分析标题，话题匹配不确认事件已发生，也不能确定涉及多家公司的报道对本股的影响。")
    if signal:
        factors = technical["factors"]
        momentum = next(f for f in factors if f["label"] == "近 5 日")
        reason += f"收盘价相对 MA5 为 {factors[0]['value']}，近 5 日涨跌 {momentum['value']}。"
        if (signal, momentum["stance"]) in {("偏强", "down"), ("偏弱", "up")}:
            reason += "次日预估与过去 5 日走势相反，不能据此确认拐点。"
        if count:
            reason += f"标题中利好 {sentiment['counts']['利好']} 条、利空 {sentiment['counts']['利空']} 条。"
        if any(f["label"] in ("RSI 超买", "RSI 超卖") for f in factors):
            notes.append("RSI 已进入极端区间，不代表价格必然反转。")
    events = Counter(topic for n in sentiment["items"] for topic in n["topics"])
    if events:
        reason += "可查阅的事件话题包括" + "、".join(k for k, _ in events.most_common(3)) + "。"
    if not metrics:
        notes.append("截至复盘日，没有可引用的同模型历史表现。")
    else:
        if metrics["signal_samples"] < 30:
            notes.append("历史明确信号不足 30 条，胜率容易波动。")
        if metrics["baseline_accuracy"] is not None and metrics["accuracy"] <= metrics["baseline_accuracy"]:
            notes.append("该区间的全量准确率未超过多数类基线。")
    return dict(symbol=symbol, name=name, as_of=day.isoformat(), source=source,
                verdict=verdict, explanation=reason, technical=technical, sentiment=sentiment,
                history=metrics, uncertainties=notes,
                disclaimer="模型概率仅来自技术面。历史统计不代表未来表现，不构成投资建议。")
