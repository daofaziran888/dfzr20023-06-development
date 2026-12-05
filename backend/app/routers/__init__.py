"""业务路由汇总：所有模块共用一套资源路由，外加跨模块API路由与限航复核单专用路由。"""
from __future__ import annotations

from app.routers import nav_review, resource, cross_module

# 限航复核单专用路由含 /api/nav_review/orders 这类两段式字面路径，
# 必须先于通用资源路由注册，避免被 /api/{module}/{entry_id}（entry_id:int）拦截。
ROUTERS = [nav_review, resource, cross_module]

# Export resource router for backward compatibility
router = resource.router
