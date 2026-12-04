"""可提库存筛选与预核回执接口。

- POST /api/pickup/searches                      按样本等条件筛选可提库存，生成结果快照
- GET  /api/pickup/searches/{id}/candidates      分页读取候选提货凭据（同一次结果依据）
- GET  /api/pickup/searches/{id}/reopen          重新打开旧候选：保留原选并说明失效项目
- POST /api/pickup/searches/{id}/selections      提交所选实物，签发预核回执（幂等）
- GET  /api/pickup/orders/{order_no}             采购入口：订单的凭据、回执、证据与通知
- POST /api/pickup/orders/{order_no}/reselections 另选批次（B 批进入订单的唯一途径）
- POST /api/pickup/samples/{id}/corrections      质检更正样本，解除回执通知进入在途
- GET  /api/pickup/messages                      采购工作台通知列表
- POST /api/pickup/messages/{id}/delivery        通知送达，订单留待重新核验
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import (
    PickupReselectionPayload,
    PickupSearchPayload,
    PickupSelectionPayload,
    SampleCorrectionPayload,
)
from app.services.pickup import pickup_service

router = APIRouter(prefix="/api/pickup", tags=["可提库存"])


@router.post("/searches")
def create_search(payload: PickupSearchPayload) -> dict[str, Any]:
    snapshot = pickup_service.create_search(payload.filters, payload.size)
    return pickup_service.list_candidates(snapshot["快照编号"], 1, payload.size)


@router.get("/searches/{snap_id}/candidates")
def list_candidates(
    snap_id: str,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    result = pickup_service.list_candidates(snap_id, page, size)
    if result is None:
        raise HTTPException(status_code=404, detail=f"结果快照 {snap_id} 不存在")
    return result


@router.get("/searches/{snap_id}/reopen")
def reopen_search(snap_id: str) -> dict[str, Any]:
    result = pickup_service.reopen_search(snap_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"结果快照 {snap_id} 不存在")
    return result


@router.post("/searches/{snap_id}/selections")
def submit_selection(snap_id: str, payload: PickupSelectionPayload) -> dict[str, Any]:
    receipt, message = pickup_service.submit_selection(
        snap_id, payload.凭据编号.strip(), payload.采购单号.strip(), payload.申请数量)
    return {"ok": receipt is not None, "message": message, "回执": receipt}


@router.get("/orders/{order_no}")
def order_context(order_no: str) -> dict[str, Any]:
    context = pickup_service.order_context(order_no)
    if context is None:
        raise HTTPException(status_code=404, detail=f"采购单 {order_no} 不存在")
    return context


@router.post("/orders/{order_no}/reselections")
def reselect(order_no: str, payload: PickupReselectionPayload) -> dict[str, Any]:
    receipt, message = pickup_service.reselect(
        order_no, payload.快照编号.strip(), payload.凭据编号.strip(), payload.申请数量)
    return {"ok": receipt is not None, "message": message, "回执": receipt}


@router.post("/samples/{sample_id}/corrections")
def correct_sample(sample_id: str, payload: SampleCorrectionPayload) -> dict[str, Any]:
    summary, message = pickup_service.correct_sample(
        sample_id, payload.更正说明.strip(), payload.负责人.strip())
    return {"ok": summary is not None, "message": message, "汇总": summary}


@router.get("/messages")
def list_messages(采购单号: str | None = Query(default=None)) -> dict[str, Any]:
    return {"items": pickup_service.list_messages(采购单号)}


@router.post("/messages/{message_id}/delivery")
def deliver_message(message_id: str) -> dict[str, Any]:
    message, note = pickup_service.deliver_message(message_id)
    return {"ok": message is not None, "message": note, "通知": message}
