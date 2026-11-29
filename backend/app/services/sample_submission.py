"""样本送检单领域服务。

承担温度保管记录的核验、收件、超限复核、预检查与正式受理流转。
阈值判定统一走 temperature.evaluate_temperature，与数据分析模块共用，
保证送检环节和分析受理环节对同一临界时长给出相同结论。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.temperature import TEMPERATURE_RANGES, evaluate_temperature
from app.store import store

# 送检单自身状态。
STATUS_SUBMITTED = "待收件"
STATUS_RECEIVED = "已收件"
STATUS_REVIEWING = "超限复核中"
STATUS_WAITING_FORMAL = "待正式受理"
STATUS_REJECTED = "适用性复核不通过"
STATUS_FORMAL = "已正式受理"

ANALYSIS_MODULE = "data_analysis"
PRECHECK_KIND = "预检查"
FORMAL_KIND = "正式分析"


class SampleSubmissionService(BaseModuleService):
    MODULE = "sample_submission"
    ENTITY = "样本送检单"
    OPERATION_TERM = "登记送检单"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "送检单号", "样本编号", "样本类型", "采集人", "送检日期",
        "温度范围", "阈值时长（分钟）", "累计偏离时长（分钟）", "温度结论",
    ]
    REQUIRED_FIELDS = ["送检单号", "样本编号", "样本类型", "阈值时长（分钟）"]
    STATUS_ORDER = [
        STATUS_SUBMITTED,
        STATUS_RECEIVED,
        STATUS_REVIEWING,
        STATUS_WAITING_FORMAL,
        STATUS_REJECTED,
        STATUS_FORMAL,
    ]
    # 动作仅用于语义登记，实际流转在 run_action 中按状态和资格控制。
    # 「补报超限温度」走专用的 supplement-temperature 接口，不在此分派。
    ACTION_RULES = {
        "分析员收件": STATUS_RECEIVED,
        "发起预检查": STATUS_RECEIVED,
        "发起超限复核": STATUS_REVIEWING,
        "适用性复核通过": STATUS_WAITING_FORMAL,
        "适用性复核不通过": STATUS_REJECTED,
        "正式受理": STATUS_FORMAL,
    }
    NEGATIVE_ACTIONS = ["适用性复核不通过"]

    def __init__(self) -> None:
        # 跨模块写入（建分析记录）需等送检单事务提交后执行，避免被事务回滚丢弃。
        self._pending: list[Any] = []

    def ensure_migrated(self) -> None:
        """对缺少核验字段的存量送检单补算一次并持久化。

        旧版本写入的记录没有温度结论等派生字段，首次访问时按当前规则
        统一补核验，保证临界时长结论在新老数据上口径一致。
        """
        if not any("温度结论" not in row for row in store.rows(self.MODULE)):
            return
        with store.edit(self.MODULE):
            for row in store.rows(self.MODULE):
                if "温度结论" in row:
                    continue
                row.setdefault("温度记录", [])
                row.setdefault("核验历史", [])
                row.setdefault("预检查记录", None)
                row.setdefault("正式分析记录", None)
                self._evaluate_into(row, "存量数据补核验")

    # ---- 登记 -------------------------------------------------------------
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        try:
            threshold = int(values.get("阈值时长（分钟）"))
            if threshold <= 0:
                raise ValueError
        except (TypeError, ValueError):
            return None, ["阈值时长（分钟）必须是正整数"]

        sample_type = str(values.get("样本类型")).strip()
        temperature_limits = values.get("温度范围") or None
        if sample_type not in TEMPERATURE_RANGES and not temperature_limits:
            return None, [f"样本类型「{sample_type}」未配置温度范围，需在登记时填写温度范围"]

        self.ensure_migrated()
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry: dict[str, Any] = {
                "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                "status": STATUS_SUBMITTED,
                "pending": True,
                "abnormal": False,
                "送检单号": str(values.get("送检单号")).strip(),
                "样本编号": str(values.get("样本编号")).strip(),
                "样本类型": sample_type,
                "采集人": str(values.get("采集人", "")).strip(),
                "送检日期": str(values.get("送检日期", "")).strip(),
                "运输区间说明": str(values.get("运输区间说明", "")).strip(),
                "温度范围": temperature_limits or "",
                "阈值时长（分钟）": threshold,
                "温度记录": list(values.get("温度记录") or []),
                "核验历史": [],
                "预检查记录": None,
                "正式分析记录": None,
                "备注说明": str(values.get("备注说明", "")).strip(),
            }
            if not entry["温度范围"]:
                entry["温度范围"] = self._evaluate(entry)["温度范围"]
            self._evaluate_into(entry, "送检登记")
            rows.append(entry)
            return self._with_eligibility(entry), []

    # ---- 查询：附带当前资格与依据 ----------------------------------------
    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        self.ensure_migrated()
        entry = super().get_entry(entry_id)
        return self._with_eligibility(entry) if entry else None

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        self.ensure_migrated()
        items, total = super().list_entries(**kwargs)
        return [self._with_eligibility(item) for item in items], total

    # ---- 动作 -------------------------------------------------------------
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        handler = {
            "分析员收件": self._receive,
            "发起预检查": self._open_precheck,
            "发起超限复核": self._start_review,
            "适用性复核通过": self._pass_review,
            "适用性复核不通过": self._fail_review,
            "正式受理": self._formal_accept,
        }.get(action)
        if handler is None:
            return None, f"动作「{action}」不属于{self.ENTITY}可执行范围"
        self.ensure_migrated()
        try:
            with store.edit(self.MODULE):
                entry = store.find(self.MODULE, entry_id)
                if entry is None:
                    return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
                result = handler(entry)
        finally:
            pending = self._pending
            self._pending = []
        # 事务提交后再执行跨模块写入，避免在送检单事务里写分析模块而丢失。
        for work in pending:
            work()
        return result

    # 收件时补报一次超限温度（也允许不补报直接收件）。
    def supplement_temperature(
        self, entry_id: int, segments: list[dict[str, Any]]
    ) -> tuple[dict[str, Any] | None, str]:
        self.ensure_migrated()
        try:
            with store.edit(self.MODULE):
                entry = store.find(self.MODULE, entry_id)
                if entry is None:
                    return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
                if entry["status"] != STATUS_RECEIVED:
                    return None, "只有处于「已收件」且分析员尚未确认的送检单才能补报超限温度"
                if not isinstance(segments, list) or not segments:
                    return None, "补报内容为空，未写入温度记录"
                entry["温度记录"] = [*entry.get("温度记录", []), *segments]
                self._evaluate_into(entry, "收件补报")
                result = (self._with_eligibility(entry), "超限温度已补报并重新核验")
        finally:
            pending = self._pending
            self._pending = []
        for work in pending:
            work()
        return result

    # ---- 具体流转 ---------------------------------------------------------
    def _receive(self, entry: dict[str, Any]) -> tuple[dict[str, Any], str]:
        if entry["status"] != STATUS_SUBMITTED:
            return None, "该送检单已收件，不能重复接收"
        entry["status"] = STATUS_RECEIVED
        self._evaluate_into(entry, "分析员收件")
        return self._with_eligibility(entry), "样本送检单已收件"

    def _open_precheck(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry["status"] not in (STATUS_RECEIVED, STATUS_REVIEWING, STATUS_WAITING_FORMAL):
            return None, "当前状态不能发起预检查"
        if entry.get("预检查记录"):
            return None, "该送检单已发起过预检查，预检查与正式结论分开保存，不重复建立"
        eligibility = self._eligibility(entry)
        if not eligibility["可开预检查"]:
            return None, eligibility["预检查限制原因"]
        analysis_id = self._defer_analysis(entry, PRECHECK_KIND)
        entry["预检查记录"] = {
            "分析记录ID": analysis_id,
            "读数": entry["累计偏离时长（分钟）"],
            "依据结论": entry["温度结论"],
        }
        self._append_history(entry, "发起预检查", f"建立预检查分析记录（data_analysis#{analysis_id}），读数单独保存")
        return self._with_eligibility(entry), f"已发起预检查，分析记录 #{analysis_id}（预检查读数不得充作正式分析结论）"

    def _start_review(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry["status"] != STATUS_RECEIVED:
            return None, "只有「已收件」送检单可以发起超限复核"
        if entry["温度结论"] != "超限":
            return None, "累计偏离未达到阈值，无需超限复核，可直接正式受理"
        entry["status"] = STATUS_REVIEWING
        entry["abnormal"] = True
        self._append_history(entry, "发起超限复核", "累计偏离达到阈值，进入样本适用性复核")
        return self._with_eligibility(entry), "已发起超限复核，等待适用性复核结论"

    def _pass_review(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry["status"] != STATUS_REVIEWING:
            return None, "只有「超限复核中」的送检单可以登记适用性复核结论"
        entry["status"] = STATUS_WAITING_FORMAL
        entry["abnormal"] = False
        self._append_history(entry, "适用性复核通过", "样本仍具备正式分析资格")
        return self._with_eligibility(entry), "适用性复核通过，可办理正式受理"

    def _fail_review(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry["status"] != STATUS_REVIEWING:
            return None, "只有「超限复核中」的送检单可以登记适用性复核结论"
        entry["status"] = STATUS_REJECTED
        entry["abnormal"] = True
        entry["pending"] = False
        self._append_history(entry, "适用性复核不通过", "样本不合格，失去正式结果签发资格")
        return self._with_eligibility(entry), "样本适用性复核不通过，不能签发正式结论"

    def _formal_accept(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        eligibility = self._eligibility(entry)
        if not eligibility["可正式受理"]:
            return None, eligibility["正式受理限制原因"]
        if entry.get("正式分析记录"):
            return None, "该送检单已办理正式受理"
        analysis_id = self._defer_analysis(entry, FORMAL_KIND)
        entry["正式分析记录"] = {
            "分析记录ID": analysis_id,
            "依据结论": entry["温度结论"],
            "累计偏离时长（分钟）": entry["累计偏离时长（分钟）"],
        }
        entry["status"] = STATUS_FORMAL
        entry["pending"] = False
        self._append_history(entry, "正式受理", f"通过样本送检单建立正式分析记录（data_analysis#{analysis_id}）")
        return self._with_eligibility(entry), f"已正式受理，正式分析记录 #{analysis_id}"

    # ---- 核验与资格 -------------------------------------------------------
    def _evaluate(self, entry: dict[str, Any]) -> dict[str, Any]:
        return evaluate_temperature(
            entry["样本类型"], entry["阈值时长（分钟）"], entry.get("温度记录")
        )

    def _evaluate_into(self, entry: dict[str, Any], stage: str) -> dict[str, Any]:
        report = self._evaluate(entry)
        entry["温度范围"] = report["温度范围"] if not entry.get("温度范围") else entry["温度范围"]
        entry["累计偏离时长（分钟）"] = report["累计偏离时长（分钟）"]
        entry["温度结论"] = report["结论"]
        entry["可核验温度记录"] = report["可核验"]
        entry["合并后温度区间"] = report["合并后区间"]
        entry["重复提交区间"] = report["重复提交区间"]
        entry["温度错误信息"] = report["错误信息"]
        if report["可核验"]:
            self._append_history(
                entry,
                stage,
                f"累计偏离 {report['累计偏离时长（分钟）']} 分钟 / 阈值 {entry['阈值时长（分钟）']} 分钟，结论：{report['结论']}",
            )
        return report

    @staticmethod
    def _append_history(entry: dict[str, Any], stage: str, detail: str) -> None:
        entry.setdefault("核验历史", []).append({"环节": stage, "说明": detail})

    def _eligibility(self, entry: dict[str, Any]) -> dict[str, Any]:
        status = entry["status"]
        review_required = entry.get("温度结论") == "超限"
        precheck_ok = status in (STATUS_RECEIVED, STATUS_REVIEWING, STATUS_WAITING_FORMAL)
        formal_ok = (
            status == STATUS_RECEIVED and not review_required
        ) or status == STATUS_WAITING_FORMAL
        reasons: dict[str, bool | str] = {
            "可开预检查": precheck_ok,
            "预检查限制原因": "" if precheck_ok else "当前状态不允许发起预检查（预检查可在收件后、复核期间或复核通过后发起）",
            "可正式受理": formal_ok,
            "正式受理限制原因": "",
            "需超限复核": review_required and status in (STATUS_RECEIVED, STATUS_REVIEWING),
            "正式受理来源单": entry["送检单号"] if formal_ok else "",
        }
        if not formal_ok:
            if status == STATUS_SUBMITTED:
                reasons["正式受理限制原因"] = "送检单尚未收件，分析员收件后方可办理"
            elif status == STATUS_RECEIVED and review_required:
                reasons["正式受理限制原因"] = "累计偏离已超限，需先发起超限复核，复核通过后从本送检单正式受理"
            elif status == STATUS_REVIEWING:
                reasons["正式受理限制原因"] = "超限复核尚未完成，复核通过后从本送检单正式受理"
            elif status == STATUS_REJECTED:
                reasons["正式受理限制原因"] = "样本适用性复核不通过，不合格样本没有正式结果签发资格"
            elif status == STATUS_FORMAL:
                reasons["正式受理限制原因"] = "该送检单已完成正式受理"
        return reasons

    def _with_eligibility(self, entry: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(entry)
        enriched.update(self._eligibility(entry))
        linked = []
        for row in store.rows(ANALYSIS_MODULE):
            if row.get("来源送检单ID") == entry["id"]:
                linked.append({
                    "分析记录ID": row["id"],
                    "受理类别": row.get("受理类别"),
                    "状态": row.get("status"),
                    "分析人": row.get("分析人", ""),
                })
        enriched["关联分析记录"] = linked
        return enriched

    # ---- 跨模块建立分析记录（预检查 / 正式分析） --------------------------
    def _defer_analysis(self, entry: dict[str, Any], kind: str) -> int:
        rows = store.rows(ANALYSIS_MODULE)
        analysis_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        payload = {
            "id": analysis_id,
            "status": "待分析",
            "pending": True,
            "abnormal": False,
            "受理类别": kind,
            "分析主题": f"{entry['样本编号']} {kind}",
            "数据来源": f"样本送检单 {entry['送检单号']}",
            "分析方法": "遗传样本温度保管核验",
            "分析结论": "",
            "可视化产出": "",
            "分析人": "",
            "分析日期": entry.get("送检日期", ""),
            "来源送检单ID": entry["id"],
            "来源送检单号": entry["送检单号"],
            "温度依据": {
                "样本类型": entry["样本类型"],
                "温度范围": entry["温度范围"],
                "阈值时长（分钟）": entry["阈值时长（分钟）"],
                "累计偏离时长（分钟）": entry["累计偏离时长（分钟）"],
                "温度结论": entry["温度结论"],
                "合并后温度区间": entry.get("合并后温度区间", []),
            },
            "续办资格": {
                "可开预检查": kind == PRECHECK_KIND,
                "可正式受理": kind == FORMAL_KIND,
                "正式受理来源单": entry["送检单号"] if kind == FORMAL_KIND else "",
            },
            "备注说明": "预检查读数不得充作正式分析结论" if kind == PRECHECK_KIND else "",
        }

        def _commit_analysis() -> None:
            with store.edit(ANALYSIS_MODULE):
                store.rows(ANALYSIS_MODULE).append(payload)

        self._pending.append(_commit_analysis)
        return analysis_id
