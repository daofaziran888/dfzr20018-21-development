"""质量检测领域服务：校验采收批次存在，校验加工批次存在，检测通过后才能确认。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class QualityTestService(BaseModuleService):
    MODULE = "quality_test"
    ENTITY = "检测报告"
    OPERATION_TERM = "提交检测"
    LIST_FIELDS = ["检测项目", "检测标准", "检测结果", "样本编号", "检测日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["检测项目", "检测标准", "检测结果"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交检测": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_HOLD = None

    def _validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        harvest_id = values.get("关联采收批次")
        if harvest_id:
            harvest = store.find_by_field("harvest", "登记编号", harvest_id)
            if harvest is None:
                errors.append(f"采收批次 {harvest_id} 不存在")
            elif harvest.get("status") != "已确认":
                errors.append(f"采收批次 {harvest_id} 状态为 {harvest.get('status')}，无法关联检测")
        process_id = values.get("关联加工批次")
        if process_id:
            proc = store.find_by_field("processing", "登记编号", process_id)
            if proc is None:
                errors.append(f"加工批次 {process_id} 不存在")
        return errors

    def _validate_action(self, entry: dict[str, Any], action: str) -> str | None:
        if action in ("提交检测", "提交确认"):
            harvest_id = entry.get("关联采收批次")
            if harvest_id:
                harvest = store.find_by_field("harvest", "登记编号", harvest_id)
                if harvest and harvest.get("status") != "已确认":
                    return f"采收批次 {harvest_id} 未确认，无法关联检测"
        return None