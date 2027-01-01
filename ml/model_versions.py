"""Web 趋势模型的本地版本库。只从受信任目录按内容摘要加载，不接受客户端路径。"""

from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
import logging
import pickle
from pathlib import Path
from tempfile import NamedTemporaryFile
import threading

import joblib

from ml.features import FEATURES
from ml.news_archive import SHANGHAI

_lock = threading.Lock()


def now_cn():
    return datetime.now(SHANGHAI)


def _publish(path, content):
    # 文件写完才发布，已存在的版本（包括首次登记时间）不可覆盖。
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        tmp.write(content)
    try:
        path.hardlink_to(temp)
    except FileExistsError:
        pass
    finally:
        temp.unlink(missing_ok=True)


def register(path, bundle=None):
    """保留原文件的副本和清单。旧模型缺少标签截止日，用首次登记日作保守上界。"""
    path = Path(path)
    folder = path.parent / "archive"
    with _lock:
        with path.open("rb") as src:
            content = src.read()
        version = sha256(content).hexdigest()
        folder.mkdir(exist_ok=True)
        manifest = folder / (version + ".json")
        artifact = folder / (version + ".joblib")
        if not manifest.exists():
            if bundle is None:
                bundle = joblib.load(BytesIO(content))
            observed = now_cn().isoformat()
            meta = {
                k: bundle[k]
                for k in (
                    "model_name",
                    "features",
                    "date_range",
                    "train_samples",
                    "test_samples",
                    "accuracy",
                    "signal_accuracy",
                    "signal_samples",
                )
            }
            meta.update(
                version=version,
                registered_at=observed,
                trained_at=bundle.get("trained_at"),
                label_through=bundle.get("label_through"),
                baseline_up=bundle.get("baseline_up"),
            )
            _publish(artifact, content)
            _publish(manifest, json.dumps(meta, ensure_ascii=False, allow_nan=False).encode())
        with manifest.open(encoding="utf8") as src:
            return json.load(src)


def register_existing(path):
    if path.exists():
        try:
            return register(path)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            ImportError,
            EOFError,
            IndexError,
            pickle.UnpicklingError,
        ):
            logging.warning("现有趋势模型不兼容，无法登记为可用版本")
    return None


def versions(path):
    rows = []
    for manifest in (path.parent / "archive").glob("*.json"):
        try:
            with manifest.open(encoding="utf8") as src:
                meta = json.load(src)
            if manifest.stem == meta["version"] and manifest.with_suffix(".joblib").exists():
                rows.append(meta)
        except (OSError, ValueError, KeyError, TypeError):
            logging.warning("跳过损坏的模型清单 %s", manifest.name)
    return sorted(rows, key=lambda m: m["registered_at"], reverse=True)


def eligible_model(path, at):
    """只给当日新预测选取标签截止日早于当日、已经完成登记的版本。"""
    register_existing(path)
    day = at.date().isoformat()
    for meta in versions(path):
        bound = meta["label_through"] or meta["registered_at"][:10]
        if (
            meta["features"] != FEATURES
            or max(bound, meta["date_range"]["test"][-1]) >= day
            or datetime.fromisoformat(meta["registered_at"]) > at
            or meta["trained_at"]
            and datetime.fromisoformat(meta["trained_at"]) > at
        ):
            continue
        with (path.parent / "archive" / (meta["version"] + ".joblib")).open("rb") as src:
            content = src.read()
        if sha256(content).hexdigest() != meta["version"]:
            logging.error("模型版本校验失败 %s", meta["version"])
            continue
        bundle = joblib.load(BytesIO(content))
        if (
            bundle["features"] == FEATURES
            and bundle.get("label_through") == meta["label_through"]
            and bundle["date_range"] == meta["date_range"]
        ):
            return meta, bundle["model"]
    return None
