"""数据分析领域服务。

在通用分析记录骨架上增加样本送检受理语义：
- 受理类别区分「预检查」与「正式分析」，二者分开保存；
- 预检查读数只能存查，不得充作正式分析结论；
- 正式结论签发前回查样本送检单，适用性复核不通过则禁止签发；
- 分析详情保留当前依据的温度记录与续办资格。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.sample_submission import (
    FORMAL_KIND,
    PRECHECK_KIND,
    STATUS_REJECTED,
)
from app.store import store

SUBMISSION_MODULE = "sample_submission"


class DataAnalysisService(BaseModuleService):
    MODULE = "data_analysis"
    ENTITY = "分析记录"
    OPERATION_TERM = "开始分析"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "受理类别", "分析主题", "数据来源", "分析方法", "分析结论",
        "来源送检单号", "温度结论", "续办资格说明", "分析人", "分析日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["分析主题", "数据来源", "分析方法"]
    STATUS_ORDER = [
        "待分析", "预检查已存", "分析中", "已报告", "待复核", "正式结论已签发",
    ]
    ACTION_RULES = {
        "开始分析": "分析中",
        "提交报告": "已报告",
        "申请复核": "待复核",
        "预检查读数存查": "预检查已存",
        "签发正式结论": "正式结论已签发",
    }
    NEGATIVE_ACTIONS = []

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(**kwargs)
        return [self._enrich(item) for item in items], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        return self._enrich(entry) if entry else None

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

            if action == "预检查读数存查":
                if entry.get("受理类别") != PRECHECK_KIND:
                    return None, "仅预检查记录可以存查读数；预检查与正式分析分开保存"
                entry["status"] = "预检查已存"
                entry["pending"] = False
                entry["分析结论"] = entry.get("分析结论") or "预检查读数存查（不作为正式分析结论）"
                return self._enrich(entry), "预检查读数已单独存查，不能据此签发正式结论"

            if action == "签发正式结论":
                if entry.get("受理类别") == PRECHECK_KIND:
                    return None, "预检查读数不得充作正式分析结论，请从样本送检单正式受理后再签发"
                submission_id = entry.get("来源送检单ID")
                if submission_id is not None:
                    submission = store.find(SUBMISSION_MODULE, submission_id)
                    if submission is None:
                        return None, "关联样本送检单缺失，无法核验样本适用性"
                    if submission["status"] == STATUS_REJECTED:
                        return None, "样本未通过适用性复核，不合格样本没有正式结果签发资格"
                entry["status"] = "正式结论已签发"
                entry["pending"] = False
                return self._enrich(entry), "正式分析结论已签发"

            return self._run_action(entry_id, action)

    @staticmethod
    def _enrich(entry: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(entry)
        basis = entry.get("温度依据") or {}
        if basis:
            enriched["温度结论"] = (
                f"{basis.get('温度结论', '')}"
                f"（累计偏离 {basis.get('累计偏离时长（分钟）', 0)} 分钟 / "
                f"阈值 {basis.get('阈值时长（分钟）', 0)} 分钟）"
            )
        else:
            enriched["温度结论"] = "无温度依据"
        qualification = entry.get("续办资格") or {}
        if qualification:
            if qualification.get("可正式受理"):
                enriched["续办资格说明"] = (
                    f"可正式受理，来源单 {qualification.get('正式受理来源单', '')}"
                )
            elif qualification.get("可开预检查"):
                enriched["续办资格说明"] = "预检查阶段，正式受理须回样本送检单办理"
            else:
                enriched["续办资格说明"] = "以送检单当前核验结论为准"
        else:
            enriched["续办资格说明"] = "—"
        enriched.setdefault("受理类别", "通用分析")
        enriched.setdefault("来源送检单号", "—")
        return enriched
