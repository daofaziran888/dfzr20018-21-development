"""业务路由汇总：通用资源路由 + 可提库存筛选专用路由。"""
from __future__ import annotations

from app.routers import pickup, resource

ROUTERS = [resource, pickup]
