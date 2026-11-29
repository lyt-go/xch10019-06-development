"""遗传样本领域服务。

样本档案沿用通用登记骨架；额外计算「温度记录核验」标记：
旧档案只填过保存条件文字、没有结构化温度记录时仍可继续查阅，
但明确标明没有可核验的温度记录。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class GeneticSampleService(BaseModuleService):
    MODULE = "genetic_sample"
    ENTITY = "样本档案"
    OPERATION_TERM = "登记样本"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "样本编号", "来源个体", "样本类型", "采集方法", "保存条件",
        "温度记录核验", "采集人", "采集日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["样本编号", "来源个体", "样本类型"]
    STATUS_ORDER = ["待采集", "已采集", "已入库", "已送检"]
    ACTION_RULES = {"登记样本": "已采集", "样本入库": "已入库", "送检分析": "已送检"}
    NEGATIVE_ACTIONS = []

    @staticmethod
    def _verification_mark(row: dict[str, Any]) -> str:
        has_log = bool(row.get("温度记录"))
        if has_log:
            return "有可核验温度记录"
        if str(row.get("保存条件") or "").strip():
            return "旧档案：仅有保存条件文字，无可核验温度记录"
        return "未登记温度记录"

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(**kwargs)
        for item in items:
            item["温度记录核验"] = self._verification_mark(item)
        return items, total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is not None:
            entry["温度记录核验"] = self._verification_mark(entry)
        return entry
