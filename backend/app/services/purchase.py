"""采购订单领域服务：校验仓储批次存在才允许下达订单，退货影响订单状态。

绑定候选提货凭据的订单：下达时校验预核回执仍然有效，下达后消费凭据，
并把回执证据写入订单，供"回执先到、更正通知后到"时查验。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.pickup import pickup_service
from app.store import store


class PurchaseService(BaseModuleService):
    MODULE = "purchase"
    ENTITY = "订单"
    OPERATION_TERM = "下达订单"
    LIST_FIELDS = ["采购商", "药材品种", "订购数量", "交货日期", "登记编号", "负责人", "生效版本", "关联提货凭据", "备注说明"]
    REQUIRED_FIELDS = ["采购商", "药材品种", "订购数量"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"下达订单": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_HOLD = None

    def _validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        warehouse_id = values.get("关联仓储批次")
        if warehouse_id:
            wh = store.find_by_field("warehouse", "登记编号", warehouse_id)
            if wh is None:
                errors.append(f"仓储批次 {warehouse_id} 不存在")
            elif wh.get("status") != "已确认":
                errors.append(f"仓储批次 {warehouse_id} 状态为 {wh.get('status')}，需先确认入库")
        voucher_id = str(values.get("关联提货凭据") or "").strip()
        if voucher_id and pickup_service.get_voucher(voucher_id) is None:
            errors.append(f"提货凭据 {voucher_id} 不存在")
        return errors

    def _validate_action(self, entry: dict[str, Any], action: str) -> str | None:
        if action == "下达订单":
            voucher_id = str(entry.get("关联提货凭据") or "").strip()
            if voucher_id:
                error = pickup_service.validate_placement(
                    voucher_id, str(entry.get("登记编号", "")), entry)
                if error:
                    return error
        if action in ("下达订单", "提交确认"):
            warehouse_id = entry.get("关联仓储批次")
            if warehouse_id:
                wh = store.find_by_field("warehouse", "登记编号", warehouse_id)
                if wh and wh.get("status") != "已确认":
                    return f"仓储批次 {warehouse_id} 未确认，无法{action}"
        return None

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super()._run_action(entry_id, action)
        if entry is not None and action == "下达订单":
            voucher_id = str(entry.get("关联提货凭据") or "").strip()
            if voucher_id:
                evidence = pickup_service.build_placement_evidence(
                    voucher_id, str(entry.get("登记编号", "")))
                if evidence:
                    # 回执先到、更正通知后到时，订单凭此证据说明 A 批下达时仍可使用
                    entry["回执证据"] = evidence
                    entry["核验状态"] = "已核验"
        return entry, message

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is not None and action == "下达订单":
            voucher_id = str(entry.get("关联提货凭据") or "").strip()
            if voucher_id:
                # 采购订单下达时消费候选提货凭据（在采购模块事务提交后执行）
                _, extra = pickup_service.consume_voucher(
                    voucher_id, str(entry.get("登记编号", "")))
                message = f"{message}；{extra}"
        return entry, message
