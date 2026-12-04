"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


# ---------- 可提库存筛选与预核回执 ----------

class PickupSearchPayload(BaseModel):
    filters: dict[str, str] = Field(default_factory=dict)
    size: int = Field(default=20, ge=1, le=200)


class PickupSelectionPayload(BaseModel):
    凭据编号: str
    采购单号: str
    申请数量: float


class PickupReselectionPayload(BaseModel):
    快照编号: str
    凭据编号: str
    申请数量: float


class SampleCorrectionPayload(BaseModel):
    更正说明: str = ""
    负责人: str = "质检员"
