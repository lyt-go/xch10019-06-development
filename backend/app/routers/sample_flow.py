"""样本送检专用接口。

通用资源路由负责列表、详情、登记和标准动作；这里只承载通用动作
无法表达的「收件补报超限温度」操作，其余流转仍走 /actions。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas import ActionResult, SupplementTemperaturePayload
from app.services import service_for
from app.services.sample_submission import SampleSubmissionService

router = APIRouter(prefix="/api/sample_submission", tags=["样本送检"])
service: SampleSubmissionService = service_for("sample_submission")  # type: ignore[assignment]


@router.post("/{entry_id}/supplement-temperature", response_model=ActionResult)
def supplement_temperature(
    entry_id: int, payload: SupplementTemperaturePayload
) -> ActionResult:
    """分析员收件后、尚未确认期间，采集人补报一次超限温度。"""
    segments = [item.model_dump() for item in payload.温度记录]
    entry, message = service.supplement_temperature(entry_id, segments)
    return ActionResult(ok=entry is not None, message=message, entry=entry)
