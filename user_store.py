"""Versioned local settings and SI model interchange."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from PySide6.QtCore import QLockFile
from dc_core.types import Model


def empty_settings():
    return {"schema_version": 1, "library": [], "selected_ids": [], "last_params": {},
            "preferences": {}, "recent": []}


def model_from_dict(values):
    if not isinstance(values, dict) or not isinstance(values.get("name"), str) or not values["name"].strip():
        raise ValueError("基体 JSON 需要非空的 name 及 SI 物理参数。")
    if "ir" in values and not isinstance(values["ir"], bool):
        raise ValueError("ir 应为 JSON 布尔值。")
    if any(type(v) not in (int, float) for k, v in values.items() if k not in ("name", "convention", "ir")):
        raise ValueError("基体的物理参数应为 SI 数值。")
    try:
        return Model(**values)
    except TypeError as exc:
        raise ValueError(f"基体 JSON 字段或类型无效 · {exc}") from exc


class UserStore:
    def __init__(self):
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        self.path = Path(os.environ.get("APRDC_CONFIG_DIR", local / "AprDC")) / "settings.json"

    def load(self):
        try:
            state = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return empty_settings()
        defaults = empty_settings()
        if not isinstance(state, dict) or state.get("schema_version") != 1 or any(
                not isinstance(state.get(k), type(v)) for k, v in defaults.items()):
            raise ValueError("本地配置格式或版本无法识别。")
        for item in state["library"]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise ValueError("基体库条目缺少有效 ID。")
            model_from_dict(item.get("params"))
        return state

    def save_session(self, selected_id, params, preferences, *, save_to_library=False):
        """Merge with the latest library under a lock shared by running instances."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(self.path) + ".lock")
        if not lock.tryLock(1000):
            raise OSError("配置文件正在使用，请稍后重试。")
        temp_path = None
        try:
            state = self.load()
            if save_to_library:
                entry = {"id": selected_id, "params": params}
                for i, item in enumerate(state["library"]):
                    if item["id"] == selected_id:
                        state["library"][i] = entry
                        break
                else:
                    state["library"].append(entry)
            state.update(selected_ids=[selected_id], last_params=params, preferences=preferences)
            with NamedTemporaryFile("w", dir=self.path.parent, encoding="utf-8", delete=False) as f:
                temp_path = Path(f.name)
                json.dump(state, f, ensure_ascii=False, indent=2, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, self.path)
            return state
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
            lock.unlock()
