"""限航复核单专用 API：复核结论、调度许可、船长签出、离线出航回报、待办与断线查询。

路由前缀 /api/nav_review，在路由汇总中先于通用资源路由注册，
因此 /api/nav_review/orders 等字面路径不会被 /api/{module}/{entry_id} 抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.services.nav_review import NavReviewService

router = APIRouter(prefix="/api/nav_review", tags=["限航复核单"])

service = NavReviewService()


@router.get("/meta")
def nav_meta() -> dict[str, Any]:
    """返回限航标准、阈值与当班核实人等口径，供前端展示。"""
    from app.nav_seed import DEFAULT_DISPATCHER, DEFAULT_DISPATCHER_ROLE, RESTRICTION_STANDARD, WAVE_LIMIT_M

    return {
        "ok": True,
        "wave_limit_m": WAVE_LIMIT_M,
        "standard": RESTRICTION_STANDARD,
        "duty_dispatcher": DEFAULT_DISPATCHER,
        "verifier_role": DEFAULT_DISPATCHER_ROLE,
        "time_fields": ["sampled_at（采样时刻）", "recorded_at（录入时间）", "actual_departure_at（实际出航时间）"],
    }


@router.get("/orders")
def list_orders(
    status: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    segment_no: str | None = Query(default=None),
) -> dict[str, Any]:
    items = service.list_orders(status=status, keyword=keyword, segment_no=segment_no)
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/orders/{review_no}")
def get_order(review_no: str) -> dict[str, Any]:
    order = service.get_order(review_no=review_no)
    if order is None:
        raise HTTPException(status_code=404, detail=f"限航复核单 {review_no} 不存在")
    return {"ok": True, "order": service.detail(order)}


@router.post("/orders")
def create_order(payload: dict[str, Any]) -> dict[str, Any]:
    return service.create_order(payload or {})


@router.post("/orders/{review_no}/evaluate")
def evaluate_order(review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.evaluate_order(review_no, payload or {})


@router.post("/orders/{review_no}/permits")
def issue_permit(review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.issue_permit(review_no, payload or {})


@router.post("/orders/{review_no}/signout-requests")
def create_signout_request(review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.create_signout_request(review_no, payload or {})


@router.get("/signout-requests/lookup")
def lookup_signout(key: str = Query(..., description="签出申请号 SO-... 或客户端请求ID")) -> dict[str, Any]:
    return service.lookup_signout(key)


@router.get("/signout-requests/{request_no}")
def get_signout_request(request_no: str) -> dict[str, Any]:
    result = service.lookup_signout(request_no)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result["message"])
    return result


@router.post("/orders/{review_no}/signout-requests/{request_no}/accept")
def accept_signout(
    review_no: str, request_no: str, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    return service.accept_signout(review_no, request_no, payload or {})


@router.post("/orders/{review_no}/departure-report")
def departure_report(review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.departure_report(review_no, payload or {})


@router.post("/orders/{review_no}/revoke-permit")
def revoke_permit(review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.revoke_permit(review_no, payload or {})


@router.post("/orders/{review_no}/delay")
def delay_order(review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.delay_order(review_no, payload or {})


@router.post("/orders/{review_no}/confirm-return")
def confirm_return(review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.confirm_return(review_no, payload or {})


@router.post("/observations")
def create_observation(payload: dict[str, Any]) -> dict[str, Any]:
    return service.create_observation(payload or {})


@router.post("/observations/{obs_id}/confirm")
def confirm_observation(obs_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.confirm_observation(obs_id, payload or {})


@router.post("/observations/{obs_id}/withdraw")
def withdraw_observation(obs_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.withdraw_observation(obs_id, payload or {})


@router.get("/todos")
def list_todos(status: str | None = Query(default=None)) -> dict[str, Any]:
    items = service.list_todos()
    if status:
        items = [t for t in items if t.get("status") == status]
    return {"ok": True, "items": items, "total": len(items)}


@router.post("/todos/{todo_no}/complete")
def complete_todo(todo_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.complete_todo(todo_no, payload or {})


@router.post("/sync")
def sync_all(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return service.sync_all(payload or {})
