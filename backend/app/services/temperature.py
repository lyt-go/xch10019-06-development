"""温度保管领域逻辑。

送检单登记与分析受理共用本模块的同一套区间合并、去重和阈值判定，
保证「临界时长」在送检环节和分析受理环节得出完全一致的结论。
"""
from __future__ import annotations

from typing import Any

# 按样本类型约定的允许保存/运输温度范围（℃，闭区间）。
TEMPERATURE_RANGES: dict[str, tuple[float, float]] = {
    "血液样本": (2.0, 8.0),
    "组织样本": (-80.0, -20.0),
    "DNA提取物": (-20.0, 4.0),
    "唾液拭子": (2.0, 25.0),
    "粪便样本": (-20.0, 8.0),
}


def parse_minutes(value: Any) -> int:
    """把 08:00 / 08:00:30 / 2026-11-29 08:00 统一换算成当日分钟数。"""
    if value is None:
        raise ValueError("缺少时间值")
    text = str(value).strip()
    if not text:
        raise ValueError("时间值为空")
    if " " in text:  # 形如 2026-11-29 08:00，取时间部分
        text = text.split(" ", 1)[1]
    parts = text.split(":")
    if len(parts) < 2:
        raise ValueError(f"时间格式无法识别：{value}")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"时间超出合法范围：{value}")
    return hour * 60 + minute


def format_clock(total_minutes: int) -> str:
    """分钟数回显为 HH:MM。"""
    hour, minute = divmod(int(total_minutes), 60)
    return f"{hour:02d}:{minute:02d}"


def merge_intervals(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """合并相交或首尾相接的连续区间。

    入参为带开始/结束分钟数的区间字典；返回合并后的区间，
    每个合并区间保留组成它的全部来源记录，供分析员核对 12、15 分钟
    这类汇总数字分别来自哪些原始运输区间。
    """
    intervals = sorted(segments, key=lambda item: (item["_start"], item["_end"]))
    merged: list[dict[str, Any]] = []
    for segment in intervals:
        if merged and segment["_start"] <= merged[-1]["_end"]:
            current = merged[-1]
            current["_end"] = max(current["_end"], segment["_end"])
            current["来源记录"].extend(segment["来源记录"])
        else:
            merged.append({
                "_start": segment["_start"],
                "_end": segment["_end"],
                "来源记录": list(segment["来源记录"]),
            })
    return merged


def normalize_segments(raw_segments: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """规范化原始温度记录，重复提交的同一运输区间只保留一次。

    返回 (去重后的区间, 被判定重复的区间, 错误信息)。
    去重键为完全相同的起止时刻；相交但不相同的区间交给合并处理。
    """
    if raw_segments is None:
        return [], [], []
    if not isinstance(raw_segments, list):
        return [], [], ["温度记录必须是区间列表"]
    unique: dict[tuple[int, int], dict[str, Any]] = {}
    duplicates: list[dict[str, Any]] = []
    errors: list[str] = []
    for index, raw in enumerate(raw_segments, start=1):
        if not isinstance(raw, dict):
            errors.append(f"第{index}条温度记录格式不正确")
            continue
        try:
            start = parse_minutes(raw.get("开始时间"))
            end = parse_minutes(raw.get("结束时间"))
        except ValueError as exc:
            errors.append(f"第{index}条温度记录：{exc}")
            continue
        if end <= start:
            errors.append(f"第{index}条温度记录结束时间必须晚于开始时间")
            continue
        key = (start, end)
        if key in unique:
            duplicates.append({
                "开始时间": raw.get("开始时间"),
                "结束时间": raw.get("结束时间"),
                "运输区间": raw.get("运输区间", ""),
                "记录来源": raw.get("记录来源", ""),
            })
            continue
        unique[key] = {
            "_start": start,
            "_end": end,
            "开始时间": raw.get("开始时间"),
            "结束时间": raw.get("结束时间"),
            "运输区间": raw.get("运输区间", f"区间{index}"),
            "记录来源": raw.get("记录来源", "采集人随单"),
        }
    return list(unique.values()), duplicates, errors


def temperature_range_text(sample_type: str) -> str:
    configured = TEMPERATURE_RANGES.get(sample_type)
    if configured is None:
        return "未配置（按送检单填写的限值核验）"
    low, high = configured
    return f"{low:g}℃~{high:g}℃"


def evaluate_temperature(
    sample_type: str,
    threshold_minutes: int,
    raw_segments: Any,
) -> dict[str, Any]:
    """按样本类型和阈值评估温度偏离，送检与受理共用此函数。

    结论规则：累计偏离时长 >= 阈值即判定「超限」，临界值两侧结论固定，
    两个环节调用同一份代码，不会出现同一时长两种结论。
    """
    segments, duplicates, errors = normalize_segments(raw_segments)
    result: dict[str, Any] = {
        "样本类型": sample_type,
        "温度范围": temperature_range_text(sample_type),
        "阈值时长（分钟）": threshold_minutes,
        "可核验": bool(segments),
        "原始区间": [
            {
                "开始时间": item["开始时间"],
                "结束时间": item["结束时间"],
                "运输区间": item["运输区间"],
                "记录来源": item["记录来源"],
            }
            for item in segments
        ],
        "重复提交区间": duplicates,
        "合并后区间": [],
        "累计偏离时长（分钟）": 0,
        "结论": "无可核验温度记录",
        "错误信息": errors,
    }
    if not segments:
        return result
    for item in segments:
        item["来源记录"] = [
            f"{item['开始时间']}-{item['结束时间']}（{item['运输区间']}，{item['记录来源']}）"
        ]
    merged = merge_intervals(segments)
    total = sum(item["_end"] - item["_start"] for item in merged)
    result["合并后区间"] = [
        {
            "开始时间": format_clock(item["_start"]),
            "结束时间": format_clock(item["_end"]),
            "时长（分钟）": item["_end"] - item["_start"],
            "来源记录": item["来源记录"],
        }
        for item in merged
    ]
    result["累计偏离时长（分钟）"] = total
    result["结论"] = "超限" if total >= int(threshold_minutes) else "未超限"
    return result
