"""限航复核单领域服务。

核心规则（与题面逐条对应）：
1. 每个航段按浪高阈值（默认 2.0m）和既定限航标准核验出航窗口；
2. 严格区分采样时刻 sampled_at、录入时间 recorded_at、实际出航时间 actual_departure_at；
3. 出航依据只取「同航段、本监测区、已确认、采样不晚于实际/计划出航」的观测，
   出航后的观测不得追溯充当本次派航依据；其他监测区即使平静也不参与本航段判定；
4. 签发许可前校验同船是否还有尚未关闭的在途许可；
5. 调度开航许可与船长实际签出/出航回报是两个动作；没有出航回执不得认定已出航；
6. 浪高达到阈值且尚未实际出航时，签出一律阻断；已确认出航的船不得被补录观测重置；
7. 限航结论同步调度待办；签出请求带 client_request_id，断线重试返回原申请。

全部聚合数据保存在 ``nav_review`` 模块的 JSON 快照中（每单内嵌观测/许可/签出/待办/事件），
跨模块只在同一事务内镜像一份到 ``env_observe``。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.nav_seed import (
    DEFAULT_DISPATCHER,
    DEFAULT_DISPATCHER_ROLE,
    RESTRICTION_STANDARD,
    WAVE_LIMIT_M,
)
from app.services.base import BaseModuleService
from app.store import store

TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def parse_dt(value: Any) -> datetime | None:
    """宽容解析业务时间字符串；无法解析返回 None。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip().replace("T", " ")
    # 去掉尾部时区/Z
    text = text.replace("Z", "").strip()
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})[ ](\d{1,2}):(\d{2})", text)
    if match:
        try:
            return datetime(
                int(match.group(1)), int(match.group(2)), int(match.group(3)),
                int(match.group(4)), int(match.group(5)),
            )
        except ValueError:
            return None
    return None


def fmt_dt(value: datetime | None) -> str | None:
    return value.strftime("%Y-%m-%d %H:%M") if value else None


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def wave_number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if value is None:
        return None
    match = re.search(r"[\d.]+", str(value))
    return float(match.group()) if match else None


def obs_display_wave(obs: dict[str, Any]) -> float | None:
    return wave_number(obs.get("wave_height_m", obs.get("wave_height")))


class NavReviewService(BaseModuleService):
    MODULE = "nav_review"
    ENTITY = "限航复核单"
    OPERATION_TERM = "重新复核"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "review_no", "segment_no", "monitor_area", "船名", "船长",
        "planned_departure_at", "verdict", "duty_dispatcher",
    ]
    REQUIRED_FIELDS = ["segment_no", "planned_departure_at"]
    STATUS_ORDER = [
        "待复核", "复核通过", "限航待处理", "在途许可拦截", "签出待受理", "签出受理受阻",
        "签出已受理", "签出已驳回", "许可已签发", "许可已收回", "船长回报在港",
        "已延后", "已出航", "返航核实中", "已闭环",
    ]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []

    # ------------------------------------------------------------------
    # 读取
    # ------------------------------------------------------------------

    def list_orders(
        self,
        *,
        status: str | None = None,
        keyword: str | None = None,
        segment_no: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = list(store.rows(self.MODULE))
        if status:
            rows = [r for r in rows if r.get("status") == status]
        if segment_no:
            rows = [r for r in rows if r.get("segment_no") == segment_no]
        if keyword:
            needle = keyword.casefold()
            rows = [
                r for r in rows
                if needle in str(r.get("review_no", "")).casefold()
                or needle in str(r.get("segment_no", "")).casefold()
                or needle in str(r.get("船名", "")).casefold()
                or needle in str(r.get("船长", "")).casefold()
                or needle in str(r.get("monitor_area", "")).casefold()
            ]
        return rows

    def get_order(
        self,
        review_no: str | None = None,
        order_id: int | None = None,
    ) -> dict[str, Any] | None:
        rows = store.rows(self.MODULE)
        if review_no is not None:
            return next((r for r in rows if r.get("review_no") == review_no), None)
        if order_id is not None:
            return store.find(self.MODULE, order_id)
        return None

    def detail(self, order: dict[str, Any]) -> dict[str, Any]:
        """返回单据副本并附上实时核验结论。"""
        result = dict(order)
        result["evaluation"] = self.evaluate(order)
        return result

    def list_todos(self) -> list[dict[str, Any]]:
        todos: list[dict[str, Any]] = []
        for order in store.rows(self.MODULE):
            for todo in order.get("todos", []):
                item = dict(todo)
                item.setdefault("review_no", order.get("review_no"))
                item.setdefault("segment_no", order.get("segment_no"))
                item.setdefault("order_status", order.get("status"))
                todos.append(item)
        rank = {"待处理": 0, "处理中": 1, "已完成": 2}
        todos.sort(key=lambda t: (rank.get(t.get("status"), 3), str(t.get("created_at", ""))))
        return todos

    def lookup_signout(self, key: str) -> dict[str, Any]:
        """断线重试/补查：按申请号或客户端请求ID找回原签出申请。"""
        key = (key or "").strip()
        if not key:
            return {"ok": False, "message": "请输入签出申请号或请求ID"}
        for order in store.rows(self.MODULE):
            for req in order.get("signout_requests", []):
                if key in (req.get("request_no"), req.get("client_request_id")):
                    return {
                        "ok": True,
                        "message": f"已查到原签出申请 {req['request_no']}，无需重复提交",
                        "request": dict(req),
                        "review_no": order.get("review_no"),
                        "order_status": order.get("status"),
                        "responsible": {
                            "name": order.get("duty_dispatcher") or DEFAULT_DISPATCHER,
                            "role": order.get("verifier_role") or DEFAULT_DISPATCHER_ROLE,
                        },
                    }
        return {"ok": False, "message": f"未找到与「{key}」对应的原签出申请，请核对申请号或请求ID"}

    # ------------------------------------------------------------------
    # 核验引擎
    # ------------------------------------------------------------------

    def _collect_observations(
        self, order: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """合并同航段各单内嵌观测（按 obs_id 去重），并收集其他监测区读数。"""
        segment = order.get("segment_no")
        area = order.get("monitor_area")
        segment_obs: list[dict[str, Any]] = []
        other_area_obs: list[dict[str, Any]] = []
        seen: set[str] = set()
        for owner in store.rows(self.MODULE):
            for obs in owner.get("observations", []):
                oid = str(obs.get("obs_id") or obs.get("id") or "")
                if oid and oid in seen:
                    continue
                if oid:
                    seen.add(oid)
                if obs.get("segment_no") == segment:
                    segment_obs.append(obs)
                elif area and obs.get("monitor_area") and obs.get("monitor_area") != area:
                    other_area_obs.append(obs)
        return segment_obs, other_area_obs

    def _open_permits_for_vessel(
        self, vessel_no: str | None, exclude_review: str | None
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """返回同船「在途未关闭」许可与其他单上「已签发未使用」许可。"""
        transit: list[dict[str, Any]] = []
        active_other: list[dict[str, Any]] = []
        if not vessel_no:
            return transit, active_other
        for owner in store.rows(self.MODULE):
            # 本单自己的许可（无论在途还是已签发）描述的是本次航段，
            # 不作为“同船尚未关闭的在途许可”拦截本单核验。
            if exclude_review and owner.get("review_no") == exclude_review:
                continue
            if owner.get("船号") != vessel_no:
                continue
            for permit in owner.get("permits", []):
                base = {
                    "permit_no": permit.get("permit_no"),
                    "status": permit.get("status"),
                    "review_no": owner.get("review_no"),
                    "船名": owner.get("船名"),
                    "船号": owner.get("船号"),
                    "issued_at": permit.get("issued_at"),
                    "actual_departure_at": owner.get("actual_departure_at"),
                    "actual_return_at": owner.get("actual_return_at"),
                    "order_status": owner.get("status"),
                }
                if permit.get("status") == "在途" and not permit.get("closed_at"):
                    transit.append(base)
                elif (
                    permit.get("status") == "已签发"
                    and owner.get("review_no") != exclude_review
                ):
                    active_other.append(base)
        return transit, active_other

    def evaluate(self, order: dict[str, Any]) -> dict[str, Any]:
        """对一单执行完整海况+许可+出航状态核验，返回结构化结论。"""
        limit = float(order.get("wave_limit_m") or WAVE_LIMIT_M)
        area = order.get("monitor_area") or ""
        planned_dt = parse_dt(order.get("planned_departure_at"))
        departed = bool(order.get("departure_confirmed"))
        actual_dt = parse_dt(order.get("actual_departure_at")) if departed else None
        boundary_dt = actual_dt or planned_dt

        segment_obs, other_area_obs = self._collect_observations(order)
        same_area = [o for o in segment_obs if o.get("monitor_area") == area]
        area_mismatch = [o for o in segment_obs if o.get("monitor_area") != area]
        confirmed = [o for o in same_area if o.get("status") == "已确认"]

        def sampled_dt(o: dict[str, Any]) -> datetime:
            return parse_dt(o.get("sampled_at")) or datetime.max

        # 出航前已确认观测：以实际出航时间（若已确认）为界，否则以计划出航时间为界。
        pre_departure = [
            o for o in confirmed
            if boundary_dt is None or sampled_dt(o) <= boundary_dt
        ]
        pre_sorted = sorted(pre_departure, key=sampled_dt)
        controlling = pre_sorted[-1] if pre_sorted else None
        pending = [o for o in same_area if o.get("status") in ("待确认", "草稿")]
        post_departure = [
            o for o in confirmed
            if actual_dt is not None and (parse_dt(o.get("sampled_at")) or datetime.min) > actual_dt
        ]
        ignored_other = [o for o in other_area_obs if o.get("status") == "已确认"]

        transit_permits, active_other_permits = self._open_permits_for_vessel(
            order.get("船号"), order.get("review_no")
        )
        responsible = {
            "name": order.get("duty_dispatcher") or DEFAULT_DISPATCHER,
            "role": order.get("verifier_role") or DEFAULT_DISPATCHER_ROLE,
        }

        checks: list[dict[str, Any]] = []
        blockers: list[dict[str, str]] = []

        # 检查1：出航前已确认观测是否存在
        if controlling is None:
            checks.append({
                "code": "basis", "label": "出航前已确认观测", "passed": False, "blocking": True,
                "detail": "本航段监测区在出航边界前没有「已确认」浪高观测，海况依据不足。",
            })
            blockers.append({"code": "no_basis", "message": "缺少出航前已确认的浪高观测，不能办理签出或签发许可"})
        else:
            wv = obs_display_wave(controlling)
            checks.append({
                "code": "basis", "label": "出航前已确认观测", "passed": True, "blocking": False,
                "detail": (
                    f"取 {controlling.get('sampled_at')} 采样、{controlling.get('recorded_at')} 录入的"
                    f"已确认观测 {controlling.get('wave_height') or (str(wv) + 'm')} 作为本次派航依据"
                    f"（观测号 {controlling.get('obs_id')}）。"
                ),
            })

        # 检查2：浪高阈值
        wave_ok = False
        if controlling is not None:
            wv = obs_display_wave(controlling)
            if wv is None:
                checks.append({
                    "code": "wave", "label": f"浪高阈值 {limit:g}m", "passed": False, "blocking": True,
                    "detail": "控制观测浪高无法解析为数值。",
                })
                blockers.append({"code": "wave_unparsed", "message": "控制观测浪高数据无效"})
            elif wv >= limit:
                wave_ok = False
                detail = (
                    f"控制观测浪高 {wv:g}m（{controlling.get('sampled_at')} 采样）"
                    f"达到限航阈值 {limit:g}m；船舶尚未实际出航，按标准不得签出。"
                )
                checks.append({
                    "code": "wave", "label": f"浪高阈值 {limit:g}m", "passed": False, "blocking": True,
                    "detail": detail,
                    "wave_height_m": wv, "limit_m": limit,
                })
                blockers.append({"code": "wave_limit", "message": detail})
            else:
                wave_ok = True
                checks.append({
                    "code": "wave", "label": f"浪高阈值 {limit:g}m", "passed": True, "blocking": False,
                    "detail": f"控制观测浪高 {wv:g}m < {limit:g}m，满足限航标准。",
                    "wave_height_m": wv, "limit_m": limit,
                })

        # 检查3：航段监测区独立判定（其他区平静不放行）
        ignored_sample = "；".join(
            f"{o.get('monitor_area')} {o.get('wave_height') or str(obs_display_wave(o)) + 'm'}"
            f"（{o.get('sampled_at')}）"
            for o in ignored_other[:3]
        )
        area_detail = f"严格按航段监测区「{area}」判定。"
        if ignored_other:
            area_detail += f" 另有 {len(ignored_other)} 条其他监测区已确认读数（如 {ignored_sample}），不参与本航段放行。"
        if area_mismatch:
            area_detail += f" 同航段标签下 {len(area_mismatch)} 条监测区不一致读数已剔除。"
        checks.append({
            "code": "area", "label": "航段监测区独立判定", "passed": True, "blocking": False,
            "detail": area_detail,
        })

        # 检查4：尚未关闭的在途许可
        if transit_permits:
            p = transit_permits[0]
            detail = (
                f"同船 {order.get('船号')} 存在尚未关闭的在途许可 {p['permit_no']}"
                f"（复核单 {p['review_no']}，实际出航 {p.get('actual_departure_at') or '—'}）。"
            )
            checks.append({
                "code": "open_permit", "label": "未关闭在途许可校验", "passed": False, "blocking": True,
                "detail": detail, "permits": transit_permits,
            })
            blockers.append({"code": "open_transit", "message": detail + " 需先核实返航并核销"})
        elif active_other_permits:
            p = active_other_permits[0]
            detail = f"同船 {order.get('船号')} 已有已签发未使用许可 {p['permit_no']}（{p['review_no']}）。"
            checks.append({
                "code": "open_permit", "label": "未关闭在途许可校验", "passed": False, "blocking": True,
                "detail": detail, "permits": active_other_permits,
            })
            blockers.append({"code": "active_permit", "message": detail})
        else:
            checks.append({
                "code": "open_permit", "label": "未关闭在途许可校验", "passed": True, "blocking": False,
                "detail": "同船无尚未关闭的在途许可，也无其他有效签发许可。",
            })

        # 检查5：实际出航回执状态（不得把无回执当成已出航）
        if departed:
            checks.append({
                "code": "departure", "label": "船长实际出航回执", "passed": True, "blocking": False,
                "detail": f"船长已回报实际出航时间 {order.get('actual_departure_at')}（回执录入 {order.get('departure_reported_at') or '—'}）。",
            })
        else:
            state = order.get("captain_departure_state") or "未回报"
            checks.append({
                "code": "departure", "label": "船长实际出航回执", "passed": True, "blocking": False,
                "detail": f"尚未收到实际出航回执（船长状态：{state}）；无回执不得认定已出航，签出资格状态以许可为准。",
            })

        already_departed = departed
        sea_verdict = "限航" if any(b["code"] == "wave_limit" for b in blockers) else (
            "数据不足" if controlling is None else "可出航"
        )
        if blockers:
            verdict = "不予放行"
        elif controlling is None:
            verdict = "材料不足"
        else:
            verdict = "可办理"
        can_issue = not blockers
        can_signout = (not already_departed) and not blockers

        next_step = self._next_step_text(
            order, ev_sea=sea_verdict, blockers=blockers, controlling=controlling,
            pending=pending, transit=transit_permits, responsible=responsible,
            already_departed=already_departed,
        )

        return {
            "sea_verdict": sea_verdict,
            "verdict": verdict,
            "can_issue_permit": can_issue,
            "can_continue_signout": can_signout,
            "already_departed": already_departed,
            "wave_limit_m": limit,
            "boundary_at": fmt_dt(boundary_dt),
            "controlling_observation": controlling,
            "basis_observations": pre_sorted,
            "pending_observations": pending,
            "post_departure_observations": post_departure,
            "ignored_other_area": ignored_other,
            "area_mismatch": area_mismatch,
            "open_transit_permits": transit_permits,
            "active_other_permits": active_other_permits,
            "checks": checks,
            "blockers": blockers,
            "responsible": responsible,
            "next_step": next_step,
        }

    @staticmethod
    def _next_step_text(
        order: dict[str, Any],
        *,
        ev_sea: str,
        blockers: list[dict[str, str]],
        controlling: dict[str, Any] | None,
        pending: list[dict[str, Any]],
        transit: list[dict[str, Any]],
        responsible: dict[str, str],
        already_departed: bool,
    ) -> str:
        name, role = responsible["name"], responsible["role"]
        who = f"负责核实人：{name}（{role}）"
        if already_departed:
            return f"船舶已确认实际出航，不再办理新的签出；遇高浪由{name}继续核实返航安排。"
        codes = {b["code"] for b in blockers}
        if "wave_limit" in codes and pending:
            latest_pending = sorted(
                pending, key=lambda o: str(o.get("sampled_at", "")), reverse=True
            )[0]
            return (
                f"该笔签出当前不能继续：已确认控制观测浪高 "
                f"{obs_display_wave(controlling):g}m≥{float(order.get('wave_limit_m') or WAVE_LIMIT_M):g}m；"
                f"同航段 {latest_pending.get('sampled_at')} 采样的 {latest_pending.get('wave_height') or ''} "
                f"补录仍为「待确认」，不能推翻高浪结论。请{name}（{role}）先核验并确认补录观测，"
                f"重新复核通过后才可受理签出，否则办理延后。{who}。"
            )
        if "wave_limit" in codes:
            return (
                f"该笔签出不能继续：浪高达到 {float(order.get('wave_limit_m') or WAVE_LIMIT_M):g}m 限航阈值，"
                f"按既定限航标准办理延后并通知船长。{who}。"
            )
        if "no_basis" in codes:
            return f"先由{name}（{role}）确认本航段出航前浪高观测，再办理复核与签出。"
        if "open_transit" in codes or "active_permit" in codes:
            pno = (transit[0]["permit_no"] if transit else blockers[0]["message"])
            return f"先由{name}（{role}）核实并核销未关闭的在途许可 {pno}，再办理本航段出航。{who}。"
        return f"海况阈值与在途许可校验均通过，可由{name}（{role}）受理签出或签发开航许可。"

    # ------------------------------------------------------------------
    # 事务内通用小工具（调用时已处于 store.edit("nav_review")）
    # ------------------------------------------------------------------

    @staticmethod
    def _at(payload: dict[str, Any] | None = None) -> str:
        value = (payload or {}).get("at") or (payload or {}).get("reported_at")
        return str(value) if value else now_str()

    @staticmethod
    def _actor(payload: dict[str, Any] | None, default: str = DEFAULT_DISPATCHER) -> str:
        return str((payload or {}).get("actor") or (payload or {}).get("dispatcher") or default)

    def _find_locked(self, orders: list[dict[str, Any]], review_no: str) -> dict[str, Any] | None:
        return next((o for o in orders if o.get("review_no") == review_no), None)

    def _next_no(self, orders: list[dict[str, Any]], prefix: str, field: str) -> str:
        date_part = datetime.now().strftime("%Y%m%d")
        max_seq = 0
        for order in orders:
            for item in order.get(field, []):
                no = str(item.get("permit_no") or item.get("request_no") or item.get("todo_no") or "")
                match = re.search(rf"{prefix}-{date_part}-(\d+)$", no)
                if match:
                    max_seq = max(max_seq, int(match.group(1)))
            for no in [order.get("review_no", "")]:
                match = re.search(rf"{prefix}-{date_part}-(\d+)$", str(no))
                if match:
                    max_seq = max(max_seq, int(match.group(1)))
        return f"{prefix}-{date_part}-{max_seq + 1:03d}"

    def _append_event(
        self, order: dict[str, Any], event_type: str, detail: str,
        actor: str = DEFAULT_DISPATCHER, at: str | None = None,
    ) -> None:
        order.setdefault("events", []).append({
            "at": at or now_str(), "actor": actor, "type": event_type, "detail": detail,
        })
        order["updated_at"] = at or now_str()

    def _add_todo(
        self,
        order: dict[str, Any],
        *,
        todo_type: str,
        title: str,
        detail: str,
        ref: str,
        assignee: str | None = None,
        priority: str = "中",
        at: str | None = None,
    ) -> dict[str, Any]:
        todos = order.setdefault("todos", [])
        for todo in todos:
            if todo.get("ref") == ref and todo.get("status") != "已完成":
                return todo
        todo = {
            "todo_no": self._next_todo_no(order),
            "type": todo_type,
            "title": title,
            "assignee": assignee or order.get("duty_dispatcher") or DEFAULT_DISPATCHER,
            "role": order.get("verifier_role") or DEFAULT_DISPATCHER_ROLE,
            "status": "待处理",
            "priority": priority,
            "created_at": at or now_str(),
            "ref": ref,
            "review_no": order.get("review_no"),
            "segment_no": order.get("segment_no"),
            "detail": detail,
        }
        todos.insert(0, todo)
        return todo

    def _next_todo_no(self, order: dict[str, Any]) -> str:
        date_part = datetime.now().strftime("%Y%m%d")
        max_seq = 0
        for todo in order.get("todos", []):
            match = re.search(rf"DB-{date_part}-(\d+)$", str(todo.get("todo_no", "")))
            if match:
                max_seq = max(max_seq, int(match.group(1)))
        # 种子编号到 006，新单从 10 起避免与种子冲突
        return f"DB-{date_part}-{max(max_seq + 1, 10):03d}"

    def _complete_todos_by_ref(
        self, order: dict[str, Any], ref: str, result: str, at: str,
        also_types: tuple[str, ...] = (),
    ) -> int:
        count = 0
        for todo in order.get("todos", []):
            if todo.get("status") == "已完成":
                continue
            if todo.get("ref") == ref or (also_types and todo.get("type") in also_types):
                todo["status"] = "已完成"
                todo["completed_at"] = at
                todo["complete_result"] = result
                count += 1
        return count

    def _resolve_todos_by_ref_across_orders(
        self, orders: list[dict[str, Any]], ref: str, result: str, at: str,
    ) -> int:
        count = 0
        for order in orders:
            count += self._complete_todos_by_ref(order, ref, result, at)
        return count

    def _sync_conclusion_todo(self, order: dict[str, Any], ev: dict[str, Any], at: str) -> None:
        controlling = ev.get("controlling_observation")
        if ev["sea_verdict"] != "限航" or not controlling:
            return
        obs_id = controlling.get("obs_id")
        wave = obs_display_wave(controlling)
        # 与观测确认时已生成的限航待办去重（ref 直接挂观测号）
        for todo in order.get("todos", []):
            if todo.get("type") == "海况限航结论" and todo.get("ref") == obs_id:
                return
        self._add_todo(
            order,
            todo_type="海况限航结论",
            title=(
                f"{order.get('monitor_area')}浪高 {wave:g}m 触发限航"
                f"（阈值 {ev['wave_limit_m']:g}m），{order.get('review_no')} 出航窗口需复核"
            ),
            detail=ev["next_step"],
            ref=obs_id or f"conclusion:{order.get('review_no')}",
            priority="高",
            at=at,
        )

    # ------------------------------------------------------------------
    # 环境观测镜像到通用 env_observe 模块（同事务）
    # ------------------------------------------------------------------

    def _mirror_env_locked(self, obs: dict[str, Any]) -> None:
        env_rows = store.rows("env_observe")
        nav_id = obs.get("obs_id")
        wave = obs_display_wave(obs) or 0.0
        impact = (
            "大风浪，暂停出海作业" if wave >= WAVE_LIMIT_M
            else "海况一般，注意安全作业" if wave >= 1.5
            else "海况良好，正常作业"
        )
        sampled = str(obs.get("sampled_at") or "")
        payload = {
            "观测日期": sampled[:10],
            "气温": obs.get("temperature", ""),
            "海风等级": obs.get("wind_level", ""),
            "浪高": obs.get("wave_height") or f"{wave:g}m",
            "降水量": obs.get("precipitation", "0mm"),
            "记录员": obs.get("recorder", ""),
            "对养殖影响": impact,
            "采样时刻": obs.get("sampled_at", ""),
            "录入时间": obs.get("recorded_at", ""),
            "监测区": obs.get("monitor_area", ""),
            "航段编号": obs.get("segment_no", ""),
            "来源": "限航复核单同步",
            "nav_obs_id": nav_id,
            "备注": obs.get("note", ""),
        }
        existing = next((r for r in env_rows if r.get("nav_obs_id") == nav_id), None)
        if existing is not None:
            existing.update({k: v for k, v in payload.items() if v != "" or k in ("气温",)})
            existing["status"] = obs.get("status", existing.get("status", "待确认"))
            existing["pending"] = existing["status"] != "已确认"
            existing["abnormal"] = wave >= WAVE_LIMIT_M
        else:
            new_id = max((int(r.get("id", 0)) for r in env_rows if str(r.get("id", "0")).isdigit()), default=0) + 1
            env_rows.append({
                "id": new_id,
                "status": obs.get("status", "待确认"),
                "pending": obs.get("status") != "已确认",
                "abnormal": wave >= WAVE_LIMIT_M,
                **payload,
            })
        store.write_module_rows("env_observe", env_rows)

    # ------------------------------------------------------------------
    # 联网对账：观测确认/同步后对各单做状态收敛
    # ------------------------------------------------------------------

    def _reconcile_order_locked(
        self, order: dict[str, Any], at: str, actor: str = "系统·联网同步"
    ) -> list[str]:
        """根据当前观测与回执收敛单据状态，返回发生的动作描述。"""
        actions: list[str] = []
        ev = self.evaluate(order)
        order["verdict"] = ev["sea_verdict"]
        controlling = ev.get("controlling_observation")
        if controlling:
            order["controlling_obs_id"] = controlling.get("obs_id")
        order["verdict_reason"] = self._reason_from_eval(ev)
        self._sync_conclusion_todo(order, ev, at)

        # 情形A：已确认出航 → 出航后高浪只转返航核实，绝不重置为待出航
        if order.get("departure_confirmed"):
            post_high = [
                o for o in ev["post_departure_observations"]
                if (obs_display_wave(o) or 0) >= float(order.get("wave_limit_m") or WAVE_LIMIT_M)
            ]
            if post_high and order.get("status") not in ("已闭环", "返航核实中"):
                obs = post_high[-1]
                order["status"] = "返航核实中"
                order["abnormal"] = True
                self._add_todo(
                    order,
                    todo_type="出航后高浪·返航核实",
                    title=(
                        f"{order.get('船名')} 已确认出航，{obs.get('monitor_area')} "
                        f"{obs.get('sampled_at')} 补录浪高 {obs.get('wave_height')}，需核实返航安排"
                    ),
                    detail=ev["next_step"] + " 出航后观测不追溯为派航依据，单据保持已出航状态。",
                    ref=str(obs.get("obs_id")),
                    priority="高",
                    at=at,
                )
                self._append_event(
                    order, "转返航核实",
                    f"出航后确认高浪 {obs.get('wave_height')}（{obs.get('obs_id')}）；"
                    "不重置待出航，生成返航核实待办。",
                    actor=actor, at=at,
                )
                actions.append(f"{order['review_no']}: 已出航后高浪 → 返航核实中")
            elif post_high and order.get("status") == "返航核实中":
                # 待办已存在时幂等，仅补事件不重复
                pass
            return actions

        # 情形B：尚未出航且持有有效签发许可 → 新确认高浪更正则收回签出资格
        active_permit = next(
            (p for p in order.get("permits", []) if p.get("status") == "已签发"), None
        )
        if active_permit and ev["sea_verdict"] == "限航":
            wave_block = next(b for b in ev["blockers"] if b["code"] == "wave_limit")
            corr = controlling
            active_permit["status"] = "已收回"
            active_permit["revoked_at"] = at
            active_permit["revoked_by"] = actor
            active_permit["revoke_reason"] = (
                f"同航段最新已确认观测 {corr.get('sampled_at')} 浪高 "
                f"{corr.get('wave_height')}≥{ev['wave_limit_m']:g}m，"
                "船长尚未回报实际出航，收回签出资格。"
            )
            order["status"] = "许可已收回"
            order["abnormal"] = True
            self._add_todo(
                order,
                todo_type="高浪更正·收回签出资格",
                title=(
                    f"{order.get('船长')} 签出资格 {active_permit['permit_no']} 已收回，"
                    "需先核实是否已实际出航"
                ),
                detail=(
                    wave_block["message"] + " 未收到船长实际出航回执，不得把无回执当成已出航；"
                    "请先联系船长回报实际出航状态：仍在港则延后，已出航则转返航核实。"
                ),
                ref=str(active_permit["permit_no"]),
                priority="高",
                at=at,
            )
            self._append_event(
                order, "收回签出资格",
                f"高浪更正后联网对账：收回许可 {active_permit['permit_no']}；"
                "船长实际出航状态未确认，生成核实待办。",
                actor=actor, at=at,
            )
            actions.append(f"{order['review_no']}: 高浪更正 → 许可 {active_permit['permit_no']} 已收回")

        # 情形C：无许可/请求的普通单，按结论更新阶段状态
        new_status = self._early_status(ev, order.get("status", ""))
        if new_status:
            order["status"] = new_status
        return actions

    def _reconcile_segment_locked(
        self, orders: list[dict[str, Any]], segment_no: str, at: str, actor: str
    ) -> list[str]:
        actions: list[str] = []
        for order in orders:
            if order.get("segment_no") == segment_no:
                actions.extend(self._reconcile_order_locked(order, at, actor))
        return actions

    def _reconcile_all_locked(self, orders: list[dict[str, Any]], at: str) -> list[str]:
        actions: list[str] = []
        for order in orders:
            actions.extend(self._reconcile_order_locked(order, at, "系统·重新联网同步"))
        return actions

    @staticmethod
    def _early_status(ev: dict[str, Any], current: str) -> str | None:
        """只在单据尚处于复核早期阶段时按核验结论收敛状态。"""
        if current not in ("待复核", "复核通过", "限航待处理", "在途许可拦截"):
            return None
        codes = {b["code"] for b in ev["blockers"]}
        if ev["sea_verdict"] == "限航":
            return "限航待处理"
        if codes & {"open_transit", "active_permit"}:
            return "在途许可拦截"
        if ev["sea_verdict"] == "可出航" and not ev["blockers"]:
            return "复核通过"
        return current

    @staticmethod
    def _reason_from_eval(ev: dict[str, Any]) -> str:
        c = ev.get("controlling_observation")
        if c is None:
            return "航段出航前缺少已确认浪高观测，海况依据不足。"
        wave = obs_display_wave(c)
        if ev["sea_verdict"] == "限航":
            return (
                f"出航前最新已确认观测为 {c.get('sampled_at')} 采样、{c.get('recorded_at')} 录入的"
                f"浪高 {wave:g}m，达到 {ev['wave_limit_m']:g}m 限航阈值；"
                f"待确认补录 {len(ev.get('pending_observations', []))} 条暂不采信。"
            )
        return (
            f"出航前已确认控制观测 {c.get('sampled_at')} 浪高 {wave:g}m "
            f"< {ev['wave_limit_m']:g}m，满足限航标准。"
        )

    # ------------------------------------------------------------------
    # 用例：建单 / 观测
    # ------------------------------------------------------------------

    def create_order(self, values: dict[str, Any]) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            order, errors = self._create_order_locked(orders, values)
            if errors:
                return {"ok": False, "message": "；".join(errors), "order": None}
            return {
                "ok": True,
                "message": f"限航复核单 {order['review_no']} 已创建，可登记航段观测并复核出航窗口",
                "order": self.detail(order),
            }

    def _create_order_locked(
        self, orders: list[dict[str, Any]], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        errors: list[str] = []
        segment_no = str(values.get("segment_no") or "").strip()
        planned = str(values.get("planned_departure_at") or "").strip()
        if not segment_no:
            errors.append("缺少航段编号")
        if not planned or parse_dt(planned) is None:
            errors.append("计划出航时间格式应为 YYYY-MM-DD HH:MM")
        if not str(values.get("船名") or "").strip():
            errors.append("缺少船名")
        if errors:
            return None, errors

        at = self._at(values)
        date_part = (parse_dt(planned) or datetime.now()).strftime("%Y%m%d")
        max_seq = 0
        max_id = 0
        for o in orders:
            max_id = max(max_id, int(o.get("id", 0) or 0))
            match = re.search(rf"XH-{date_part}-(\d+)$", str(o.get("review_no", "")))
            if match:
                max_seq = max(max_seq, int(match.group(1)))
        review_no = values.get("review_no") or f"XH-{date_part}-{max_seq + 1:03d}"
        if any(o.get("review_no") == review_no for o in orders):
            return None, [f"复核单号 {review_no} 已存在"]

        limit = wave_number(values.get("wave_limit_m")) or WAVE_LIMIT_M
        order: dict[str, Any] = {
            "id": max_id + 1,
            "review_no": review_no,
            "status": "待复核",
            "pending": True,
            "abnormal": False,
            "created_at": at,
            "updated_at": at,
            "segment_no": segment_no,
            "segment_name": str(values.get("segment_name") or f"{values.get('monitor_area') or ''}航段").strip(),
            "monitor_area": str(values.get("monitor_area") or "").strip(),
            "area_code": str(values.get("area_code") or "").strip(),
            "ship_schedule_id": values.get("ship_schedule_id"),
            "船名": str(values.get("船名") or "").strip(),
            "船号": str(values.get("船号") or "").strip(),
            "船长": str(values.get("船长") or "").strip(),
            "作业类型": str(values.get("作业类型") or "").strip(),
            "planned_departure_at": planned.replace("T", " "),
            "original_planned_departure_at": planned.replace("T", " "),
            "actual_departure_at": None,
            "departure_reported_at": None,
            "actual_return_at": None,
            "departure_confirmed": False,
            "captain_departure_state": "未回报",
            "wave_limit_m": limit,
            "restriction_standard": str(values.get("restriction_standard") or RESTRICTION_STANDARD),
            "duty_dispatcher": str(values.get("duty_dispatcher") or DEFAULT_DISPATCHER).strip(),
            "verifier_role": DEFAULT_DISPATCHER_ROLE,
            "verdict": "待复核",
            "verdict_reason": "",
            "controlling_obs_id": None,
            "remark": str(values.get("remark") or ""),
            "observations": [],
            "permits": [],
            "signout_requests": [],
            "departure_reports": [],
            "todos": [],
            "events": [],
            "delays": [],
        }
        if not order["monitor_area"]:
            # 未显式给监测区时，用航段编号兜底，保证航段独立判定可运行
            order["monitor_area"] = segment_no
        self._append_event(
            order, "创建复核单",
            f"创建限航复核单，计划 {order['planned_departure_at']} 出航，"
            f"适用浪高阈值 {limit:g}m。",
            actor=order["duty_dispatcher"], at=at,
        )
        orders.append(order)
        return order, []

    def create_observation(self, values: dict[str, Any]) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            segment_no = str(values.get("segment_no") or "").strip()
            sampled_at = str(values.get("sampled_at") or "").strip()
            wave = wave_number(values.get("wave_height_m", values.get("wave_height")))
            if not segment_no:
                return {"ok": False, "message": "缺少航段编号 segment_no", "observation": None}
            if not sampled_at or parse_dt(sampled_at) is None:
                return {"ok": False, "message": "采样时刻格式应为 YYYY-MM-DD HH:MM", "observation": None}
            if wave is None:
                return {"ok": False, "message": "浪高需为数值（单位 m）", "observation": None}
            owners = [o for o in orders if o.get("segment_no") == segment_no]
            if not owners:
                return {"ok": False, "message": f"未找到航段 {segment_no} 的限航复核单，请先建单", "observation": None}

            at = self._at(values)
            recorded_at = str(values.get("recorded_at") or at).replace("T", " ")
            status = str(values.get("status") or "待确认").strip()
            all_obs = [
                o for order in orders for o in order.get("observations", [])
            ]
            obs_id = str(values.get("obs_id") or f"OBS-NEW-{datetime.now():%H%M%S}-{len(all_obs) + 1:03d}")
            if any(str(o.get("obs_id")) == obs_id for o in all_obs):
                return {"ok": False, "message": f"观测号 {obs_id} 已存在", "observation": None}
            area = str(values.get("monitor_area") or owners[0].get("monitor_area") or "").strip()
            obs = {
                "obs_id": obs_id,
                "segment_no": segment_no,
                "monitor_area": area,
                "sampled_at": sampled_at.replace("T", " "),
                "recorded_at": recorded_at.replace("T", " "),
                "confirmed_at": at if status == "已确认" else None,
                "wave_height_m": wave,
                "wave_height": f"{wave:g}m",
                "wind_level": str(values.get("wind_level") or ""),
                "recorder": str(values.get("recorder") or values.get("记录员") or ""),
                "source": str(values.get("source") or ("迟到补录" if parse_dt(recorded_at) and parse_dt(sampled_at) and (parse_dt(recorded_at) - parse_dt(sampled_at)).total_seconds() > 300 else "人工观测")),
                "status": status,
                "note": str(values.get("note") or ""),
            }
            for owner in owners:
                owner.setdefault("observations", []).append(dict(obs))
                self._append_event(
                    owner,
                    "观测确认" if status == "已确认" else "观测录入",
                    (
                        f"录入 {area} {obs['sampled_at']} 采样浪高 {obs['wave_height']}"
                        f"（{obs_id}），状态：{status}。"
                    ),
                    actor=obs["recorder"] or DEFAULT_DISPATCHER, at=at,
                )
            if status == "已确认":
                self._mirror_env_locked(obs)
                actions = self._reconcile_segment_locked(
                    orders, segment_no, at, actor=obs["recorder"] or "观测确认同步"
                )
            else:
                actions = []
            return {
                "ok": True,
                "message": f"观测 {obs_id} 已登记（{status}），同航段 {len(owners)} 张复核单已同步",
                "observation": obs,
                "reconciled": actions,
            }

    def confirm_observation(self, obs_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            at = self._at(payload)
            actor = self._actor(payload, default=DEFAULT_DISPATCHER)
            target = None
            segment_no = None
            for order in orders:
                for obs in order.get("observations", []):
                    if str(obs.get("obs_id")) == str(obs_id):
                        target = obs
                        segment_no = obs.get("segment_no")
                        break
                if target:
                    break
            if target is None:
                return {"ok": False, "message": f"观测 {obs_id} 不存在", "observation": None}
            if target.get("status") == "已确认":
                return {"ok": False, "message": f"观测 {obs_id} 已是已确认状态", "observation": target}

            for order in orders:
                for obs in order.get("observations", []):
                    if str(obs.get("obs_id")) == str(obs_id):
                        obs["status"] = "已确认"
                        obs["confirmed_at"] = at
            self._mirror_env_locked(target)
            for order in orders:
                if order.get("segment_no") == segment_no:
                    self._append_event(
                        order, "观测确认",
                        f"观测 {obs_id}（{target.get('sampled_at')} 采样，浪高 {target.get('wave_height')}）"
                        f"经{actor}确认受理，重新核验出航窗口。",
                        actor=actor, at=at,
                    )
            actions = self._reconcile_segment_locked(orders, segment_no or "", at, actor=actor)
            return {
                "ok": True,
                "message": f"观测 {obs_id} 已确认，限航复核结论已重新计算并同步调度待办",
                "observation": target,
                "reconciled": actions,
            }

    def withdraw_observation(self, obs_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            at = self._at(payload)
            found = False
            segment_no = None
            for order in orders:
                for obs in order.get("observations", []):
                    if str(obs.get("obs_id")) == str(obs_id):
                        obs["status"] = "已撤回"
                        found = True
                        segment_no = obs.get("segment_no")
            if not found:
                return {"ok": False, "message": f"观测 {obs_id} 不存在"}
            actions = self._reconcile_segment_locked(orders, segment_no or "", at, actor=self._actor(payload))
            return {"ok": True, "message": f"观测 {obs_id} 已撤回并重新核验", "reconciled": actions}

    # ------------------------------------------------------------------
    # 用例：复核 / 许可 / 签出 / 出航回报
    # ------------------------------------------------------------------

    def evaluate_order(self, review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            order = self._find_locked(orders, review_no)
            if order is None:
                return {"ok": False, "message": f"限航复核单 {review_no} 不存在", "order": None}
            return self._evaluate_locked(order, payload or {})

    def _evaluate_locked(self, order: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        at = self._at(payload)
        ev = self.evaluate(order)
        order["verdict"] = ev["sea_verdict"]
        if ev.get("controlling_observation"):
            order["controlling_obs_id"] = ev["controlling_observation"].get("obs_id")
        order["verdict_reason"] = self._reason_from_eval(ev)
        order["updated_at"] = at
        self._sync_conclusion_todo(order, ev, at)
        new_status = self._early_status(ev, order.get("status", ""))
        if new_status:
            order["status"] = new_status
        self._append_event(
            order, "重新复核",
            f"按当前已确认观测与在途许可重新核验：{ev['verdict']}；{ev['next_step']}",
            actor=self._actor(payload), at=at,
        )
        return {"ok": True, "message": f"复核完成：{ev['sea_verdict']} / {ev['verdict']}", "order": self.detail(order), "decision": ev}

    def issue_permit(self, review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            order = self._find_locked(orders, review_no)
            if order is None:
                return {"ok": False, "message": f"限航复核单 {review_no} 不存在", "order": None}
            return self._issue_permit_locked(order, payload or {})

    def _issue_permit_locked(self, order: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        at = self._at(payload)
        actor = self._actor(payload)
        ev = self.evaluate(order)
        if order.get("departure_confirmed"):
            return {
                "ok": False,
                "message": "该船已确认实际出航，无需再签发开航许可；如遇高浪请转返航核实",
                "order": self.detail(order), "decision": ev,
            }
        active = [p for p in order.get("permits", []) if p.get("status") in ("已签发", "在途")]
        if active:
            return {
                "ok": False,
                "message": f"该复核单已有有效许可 {active[-1].get('permit_no')}，不能重复签发",
                "order": self.detail(order), "decision": ev,
            }
        if ev["blockers"]:
            msg = "无法签发开航许可：" + "；".join(
                b["message"].rstrip("。；; ") for b in ev["blockers"]
            )
            msg += f"。负责核实人：{ev['responsible']['name']}（{ev['responsible']['role']}）"
            return {"ok": False, "message": msg, "order": self.detail(order), "decision": ev}

        permit_no = self._next_no(store.rows(self.MODULE), "XK", "permits")
        permit = {
            "permit_no": permit_no,
            "status": "已签发",
            "issued_at": at,
            "issued_by": actor,
            "based_on_obs_id": (ev.get("controlling_observation") or {}).get("obs_id"),
            "captain_accepted_at": None,
            "captain_accepted_by": None,
            "revoked_at": None,
            "revoked_by": None,
            "revoke_reason": None,
            "closed_at": None,
        }
        order.setdefault("permits", []).append(permit)
        order["status"] = "许可已签发"
        order["pending"] = True
        self._append_event(
            order, "签发开航许可",
            f"调度签发开航许可 {permit_no}（调度动作）；依据观测 {permit['based_on_obs_id']}，"
            f"浪高 {ev['controlling_observation'].get('wave_height')}；船长可凭复核单在船端领取。",
            actor=actor, at=at,
        )
        return {
            "ok": True,
            "message": f"开航许可 {permit_no} 已签发；船长领取后可提交签出，实际出航时间以船长回执为准",
            "order": self.detail(order), "decision": ev, "permit": permit,
        }

    def create_signout_request(self, review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            order = self._find_locked(orders, review_no)
            if order is None:
                return {"ok": False, "message": f"限航复核单 {review_no} 不存在"}
            payload = payload or {}
            client_id = str(payload.get("client_request_id") or "").strip()
            # 幂等：断线重试携带同一请求ID时，返回原申请
            if client_id:
                for owner in orders:
                    for req in owner.get("signout_requests", []):
                        if req.get("client_request_id") == client_id:
                            req["attempts"] = int(req.get("attempts", 1)) + 1
                            req["replayed"] = True
                            self._append_event(
                                owner, "签出断线重试",
                                f"携带原请求ID {client_id} 重试，查到原签出申请 {req['request_no']}（状态 {req['status']}），未重复创建。",
                                actor=req.get("captain") or "船长", at=self._at(payload),
                            )
                            return {
                                "ok": True, "replayed": True,
                                "message": f"断线重试：已查到原签出申请 {req['request_no']}，未重复受理",
                                "request": dict(req), "order": self.detail(owner),
                            }
            if order.get("departure_confirmed"):
                return {"ok": False, "message": "该船已确认实际出航，签出申请无需提交；高浪情况请走返航核实"}

            at = self._at(payload)
            request_no = self._next_no(orders, "SO", "signout_requests")
            req = {
                "request_no": request_no,
                "client_request_id": client_id or f"CAP-SO-{datetime.now():%Y%m%d%H%M%S}-{len(order.get('signout_requests', [])) + 1}",
                "requested_at": str(payload.get("requested_at") or at).replace("T", " "),
                "channel": str(payload.get("channel") or "船载终端"),
                "captain": str(payload.get("captain") or order.get("船长") or ""),
                "status": "待受理",
                "note": str(payload.get("note") or "船长提交签出请求，等待调度按海况核验受理"),
                "attempts": 1,
                "replayed": False,
                "accepted_at": None,
                "accepted_by": None,
                "decision": None,
            }
            order.setdefault("signout_requests", []).append(req)
            if order.get("status") not in ("许可已收回", "签出已受理"):
                order["status"] = "签出待受理"
            self._add_todo(
                order,
                todo_type="签出受理核验",
                title=f"{order.get('planned_departure_at')} 计划出航签出申请 {request_no} 待受理",
                detail=f"船长 {req['captain']} 提交签出请求；受理时按出航前已确认观测与在途许可核验。",
                ref=request_no,
                priority="高" if order.get("abnormal") else "中",
                at=at,
            )
            self._append_event(
                order, "签出申请",
                f"船长提交签出申请 {request_no}（请求ID {req['client_request_id']}，渠道 {req['channel']}），等待受理。",
                actor=req["captain"] or "船长", at=at,
            )
            return {
                "ok": True, "replayed": False,
                "message": f"签出申请 {request_no} 已受理排队；调度核验前不视为已出航",
                "request": req, "order": self.detail(order),
            }

    def accept_signout(
        self, review_no: str, request_no: str | None = None, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            order = self._find_locked(orders, review_no)
            if order is None:
                return {"ok": False, "message": f"限航复核单 {review_no} 不存在"}
            return self._accept_signout_locked(order, request_no, payload or {})

    def _accept_signout_locked(
        self, order: dict[str, Any], request_no: str | None, payload: dict[str, Any]
    ) -> dict[str, Any]:
        at = self._at(payload)
        actor = self._actor(payload)
        requests = order.get("signout_requests", [])
        if request_no:
            req = next((r for r in requests if r.get("request_no") == request_no), None)
        else:
            req = next(
                (r for r in reversed(requests) if r.get("status") in ("待受理", "受理受阻")),
                None,
            )
        if req is None:
            return {"ok": False, "message": "没有待受理（或受理受阻）的签出申请", "order": self.detail(order)}

        ev = self.evaluate(order)
        if ev["already_departed"]:
            req["status"] = "已驳回"
            req["decision"] = ev["next_step"]
            self._append_event(order, "签出受理驳回", ev["next_step"], actor=actor, at=at)
            return {
                "ok": False,
                "message": "该船已确认实际出航，签出申请不能重复受理；请转返航核实",
                "decision": ev, "request": req, "order": self.detail(order),
            }

        if not ev["can_continue_signout"]:
            reasons = "；".join(b["message"].rstrip("。；; ") for b in ev["blockers"])
            req["status"] = "受理受阻"
            req["decision"] = reasons
            req["blocked_at"] = at
            req["blocked_by"] = actor
            order["status"] = "签出受理受阻"
            order["abnormal"] = True
            self._add_todo(
                order,
                todo_type="签出受理核验",
                title=(
                    f"签出 {req['request_no']} 不能继续：{ev['responsible']['name']} 负责核实"
                    f"（{ev['sea_verdict']}）"
                ),
                detail=ev["next_step"],
                ref=req["request_no"],
                priority="高",
                at=at,
            )
            self._append_event(
                order, "签出受理受阻",
                f"受理核验未通过：{reasons}。{ev['next_step']}",
                actor=actor, at=at,
            )
            return {
                "ok": False,
                "message": f"这笔签出不能继续：{reasons}。负责核实人：{ev['responsible']['name']}（{ev['responsible']['role']}）",
                "decision": ev, "request": req, "order": self.detail(order),
            }

        req["status"] = "已受理"
        req["accepted_at"] = at
        req["accepted_by"] = actor
        req["decision"] = ev["next_step"]
        order["status"] = "签出已受理"
        self._complete_todos_by_ref(order, req["request_no"], f"签出已受理：{ev['next_step']}", at)
        self._append_event(
            order, "受理签出",
            f"受理签出申请 {req['request_no']}：{ev['next_step']}（受理不等于已出航，实际出航时间待船长回执）。",
            actor=actor, at=at,
        )
        return {
            "ok": True,
            "message": f"签出申请 {req['request_no']} 已受理；请船长上报实际出航时间作为出航回执",
            "decision": ev, "request": req, "order": self.detail(order),
        }

    def departure_report(self, review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            order = self._find_locked(orders, review_no)
            if order is None:
                return {"ok": False, "message": f"限航复核单 {review_no} 不存在"}
            payload = payload or {}
            client_id = str(payload.get("client_request_id") or "").strip()
            if client_id:
                for report in order.get("departure_reports", []):
                    if report.get("client_request_id") == client_id:
                        return {
                            "ok": True, "replayed": True,
                            "message": f"离线补报重试：已收到原出航回报（{report.get('actual_departure_at')}），未重复登记",
                            "report": dict(report), "order": self.detail(order),
                        }

            at = self._at(payload)
            kind = str(payload.get("report_type") or ("departed" if payload.get("actual_departure_at") else "in_port"))
            reports = order.setdefault("departure_reports", [])
            if kind == "in_port" or not payload.get("actual_departure_at"):
                report = {
                    "report_no": f"DEP-{datetime.now():%Y%m%d%H%M%S}-{len(reports) + 1}",
                    "client_request_id": client_id or f"CAP-DEP-{datetime.now():%Y%m%d%H%M%S}-{len(reports) + 1}",
                    "report_type": "in_port",
                    "actual_departure_at": None,
                    "reported_at": at,
                    "channel": str(payload.get("channel") or "船载终端（离线补报）"),
                    "captain": str(payload.get("captain") or order.get("船长") or ""),
                    "note": str(payload.get("note") or "船长回报：船舶仍在港，未实际出航"),
                }
                reports.append(report)
                order["captain_departure_state"] = "船长回报未出航"
                self._append_event(
                    order, "船长状态回报",
                    f"船长 {report['captain']} 依据已领取复核单回报：仍在港、未实际出航（{at}）。",
                    actor=report["captain"] or "船长", at=at,
                )
                if order.get("status") == "许可已收回":
                    self._add_todo(
                        order,
                        todo_type="延后处置",
                        title=f"{order.get('船名')} 船长确认仍在港，请办理延后或重新复核后再签发",
                        detail="船长已回报未出航，收回资格的核实闭环；调度可办理延后，或在海况合格后重新签发许可。",
                        ref=f"in-port-{report['report_no']}",
                        priority="高", at=at,
                    )
                return {
                    "ok": True, "replayed": False,
                    "message": "已登记船长「仍在港未出航」回报；该单未记为已出航",
                    "report": report, "order": self.detail(order),
                }

            actual_raw = str(payload.get("actual_departure_at")).replace("T", " ")
            actual_dt = parse_dt(actual_raw)
            if actual_dt is None:
                return {"ok": False, "message": "实际出航时间格式应为 YYYY-MM-DD HH:MM", "order": self.detail(order)}
            actual_at = fmt_dt(actual_dt)
            report = {
                "report_no": f"DEP-{datetime.now():%Y%m%d%H%M%S}-{len(reports) + 1}",
                "client_request_id": client_id or f"CAP-DEP-{datetime.now():%Y%m%d%H%M%S}-{len(reports) + 1}",
                "report_type": "departed",
                "actual_departure_at": actual_at,
                "reported_at": str(payload.get("reported_at") or at).replace("T", " "),
                "channel": str(payload.get("channel") or "船载终端（离线补报）"),
                "captain": str(payload.get("captain") or order.get("船长") or ""),
                "note": str(payload.get("note") or "船上依据已领到的复核单上报实际出航时间"),
            }
            reports.append(report)
            order["actual_departure_at"] = actual_at
            order["departure_reported_at"] = report["reported_at"]
            order["departure_report_request_id"] = report["client_request_id"]
            order["departure_confirmed"] = True
            order["captain_departure_state"] = "已确认出航"
            order["status"] = "已出航"
            for permit in order.get("permits", []):
                if permit.get("status") == "已签发":
                    permit["status"] = "在途"
                    permit["departed_at"] = actual_at
            self._append_event(
                order, "实际出航回报",
                f"船长 {report['captain']} 依据已领取复核单上报实际出航时间 {actual_at}"
                f"（回执 {report['reported_at']}，渠道 {report['channel']}，请求ID {report['client_request_id']}）。"
                "出航回执确认，单据置为已出航，后续补录观测不得重置。",
                actor=report["captain"] or "船长", at=report["reported_at"],
            )
            actions = self._reconcile_order_locked(order, report["reported_at"], actor="出航回报触发核验")
            return {
                "ok": True, "replayed": False,
                "message": f"已确认实际出航时间 {actual_at}；如出航后有高浪补录将自动转返航核实",
                "report": report, "order": self.detail(order), "reconciled": actions,
            }

    def revoke_permit(self, review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            order = self._find_locked(orders, review_no)
            if order is None:
                return {"ok": False, "message": f"限航复核单 {review_no} 不存在"}
            return self._revoke_locked(order, payload or {})

    def _revoke_locked(self, order: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        at = self._at(payload)
        actor = self._actor(payload)
        active = next((p for p in order.get("permits", []) if p.get("status") == "已签发"), None)
        if active is None:
            latest = order.get("permits", [])[-1] if order.get("permits") else None
            if latest and latest.get("status") == "已收回":
                return {"ok": False, "message": f"许可 {latest.get('permit_no')} 的签出资格已收回，无需重复操作", "order": self.detail(order)}
            if order.get("departure_confirmed"):
                return {"ok": False, "message": "船舶已确认实际出航，不能收回签出资格；请转返航核实安排", "order": self.detail(order)}
            return {"ok": False, "message": "该复核单没有可收回的有效开航许可", "order": self.detail(order)}
        reason = str(payload.get("reason") or "").strip() or (
            "海况核验发现同航段已确认浪高达到 2.0m 限航阈值，且船长尚未回报实际出航"
        )
        active["status"] = "已收回"
        active["revoked_at"] = at
        active["revoked_by"] = actor
        active["revoke_reason"] = reason
        order["status"] = "许可已收回"
        order["abnormal"] = True
        self._add_todo(
            order,
            todo_type="高浪更正·收回签出资格",
            title=f"{order.get('船长')} 签出资格 {active['permit_no']} 已收回，需先核实是否已实际出航",
            detail=(
                reason + " 未收到船长实际出航回执，不得把尚未收到回执当成已经出航；"
                "需船长先回报实际出航状态再处理：在港则延后，已出航则核实返航。"
            ),
            ref=str(active["permit_no"]),
            priority="高", at=at,
        )
        self._append_event(
            order, "收回签出资格",
            f"收回许可 {active['permit_no']} 的船长签出资格：{reason}",
            actor=actor, at=at,
        )
        return {
            "ok": True,
            "message": f"许可 {active['permit_no']} 签出资格已收回；请值班调度先核实船长实际出航状态",
            "order": self.detail(order), "permit": active,
        }

    def delay_order(self, review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            order = self._find_locked(orders, review_no)
            if order is None:
                return {"ok": False, "message": f"限航复核单 {review_no} 不存在"}
            return self._delay_locked(order, payload or {})

    def _delay_locked(self, order: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        at = self._at(payload)
        actor = self._actor(payload)
        reason = str(payload.get("reason") or "海况达到限航阈值，调度办理延后").strip()
        new_planned = str(payload.get("new_planned_at") or "").replace("T", " ").strip()
        order.setdefault("delays", []).append({
            "at": at, "actor": actor, "reason": reason,
            "previous_planned_at": order.get("planned_departure_at"),
            "new_planned_at": new_planned or None,
        })
        if new_planned and parse_dt(new_planned):
            order["planned_departure_at"] = fmt_dt(parse_dt(new_planned))
        for permit in order.get("permits", []):
            if permit.get("status") == "已签发":
                permit["status"] = "已延后"
        order["status"] = "已延后"
        self._add_todo(
            order,
            todo_type="延后跟踪",
            title=f"{order.get('review_no')} 已办理延后：{reason}",
            detail=f"延后原因：{reason}；新计划出航时间：{order.get('planned_departure_at')}。海况回落并重新复核通过后可重新签发。",
            ref=f"delay-{len(order['delays'])}",
            priority="中", at=at,
        )
        self._append_event(
            order, "办理延后",
            f"调度办理出航延后：{reason}；计划时间调整为 {order.get('planned_departure_at')}。",
            actor=actor, at=at,
        )
        return {"ok": True, "message": f"复核单 {order['review_no']} 已办理延后", "order": self.detail(order)}

    def confirm_return(self, review_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            order = self._find_locked(orders, review_no)
            if order is None:
                return {"ok": False, "message": f"限航复核单 {review_no} 不存在"}
            payload = payload or {}
            at = self._at(payload)
            actor = self._actor(payload)
            return_at = str(payload.get("actual_return_at") or at).replace("T", " ")
            if not order.get("departure_confirmed"):
                return {"ok": False, "message": "该单尚未确认实际出航，不能核销返航；请先取得船长出航回执", "order": self.detail(order)}
            for permit in order.get("permits", []):
                if permit.get("status") == "在途":
                    permit["status"] = "已关闭"
                    permit["closed_at"] = at
            order["actual_return_at"] = return_at
            order["status"] = "已闭环"
            result_text = f"已确认返航 {return_at}，在途许可核销关闭"
            self._complete_todos_by_ref(
                order, "", result_text, at,
                also_types=("出航后高浪·返航核实", "签出受理核验", "海况限航结论"),
            )
            # 跨单核销引用本单许可的待办（例如新航段的“在途许可未关闭”）
            for permit in order.get("permits", []):
                if permit.get("permit_no"):
                    self._resolve_todos_by_ref_across_orders(
                        orders, str(permit["permit_no"]), result_text, at
                    )
            self._append_event(
                order, "确认返航核销",
                f"当班调度核实返航安排并确认实际返航 {return_at}；在途许可已关闭，同船新航段在途校验解除。",
                actor=actor, at=at,
            )
            return {"ok": True, "message": "返航已确认，在途许可关闭，复核单闭环", "order": self.detail(order)}

    def complete_todo(self, todo_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            at = self._at(payload)
            result = str((payload or {}).get("result") or "已处理完成")
            for order in orders:
                for todo in order.get("todos", []):
                    if todo.get("todo_no") == todo_no:
                        todo["status"] = "已完成"
                        todo["completed_at"] = at
                        todo["complete_result"] = result
                        self._append_event(
                            order, "待办完成",
                            f"调度待办 {todo_no}（{todo.get('type')}）标记完成：{result}",
                            actor=self._actor(payload), at=at,
                        )
                        return {"ok": True, "message": f"待办 {todo_no} 已完成", "todo": todo}
            return {"ok": False, "message": f"待办 {todo_no} 不存在"}

    def sync_all(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """两端重新联网：重算全部单据并收敛状态（幂等），返回对账动作。"""
        with store.edit(self.MODULE):
            orders = store.rows(self.MODULE)
            at = self._at(payload)
            actions = self._reconcile_all_locked(orders, at)
            pending_requests = [
                {
                    "request_no": req.get("request_no"),
                    "review_no": o.get("review_no"),
                    "status": req.get("status"),
                    "client_request_id": req.get("client_request_id"),
                }
                for o in orders for req in o.get("signout_requests", [])
                if req.get("status") in ("待受理", "受理受阻")
            ]
            pending_reports = [
                {"review_no": o.get("review_no"), "state": o.get("captain_departure_state")}
                for o in orders if not o.get("departure_confirmed")
            ]
            return {
                "ok": True,
                "message": f"联网同步完成：对账动作 {len(actions)} 项，待受理签出 {len(pending_requests)} 笔",
                "synced_at": at,
                "actions": actions,
                "pending_signout_requests": pending_requests,
                "awaiting_departure_report": pending_reports,
                "orders": [self.detail(o) for o in orders],
            }

    # ------------------------------------------------------------------
    # 通用资源路由适配（/api/nav_review 标准 CRUD + 动作）
    # ------------------------------------------------------------------

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        orders = store.rows(self.MODULE)
        return self._create_order_locked(orders, values)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        order = store.find(self.MODULE, entry_id)
        if order is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        dispatch = {
            "重新复核": lambda: self._evaluate_locked(order, {}),
            "复核": lambda: self._evaluate_locked(order, {}),
            "签发开航许可": lambda: self._issue_permit_locked(order, {}),
            "受理签出": lambda: self._accept_signout_locked(order, None, {}),
            "收回签出资格": lambda: self._revoke_locked(order, {}),
            "办理延后": lambda: self._delay_locked(order, {}),
            "确认返航核销": lambda: self._confirm_return_via_action(order),
            "上报实际出航": lambda: self._depart_now(order),
            "确认最新观测": lambda: self._confirm_latest_pending(order),
        }
        handler = dispatch.get(action)
        if handler is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        result = handler()
        if not result.get("ok"):
            return None, result.get("message", "操作未通过业务核验")
        return result.get("order") or order, result.get("message", f"{self.ENTITY}已{action}")

    def _confirm_return_via_action(self, order: dict[str, Any]) -> dict[str, Any]:
        return self._confirm_return_locked_direct(order, {})

    def _confirm_return_locked_direct(self, order: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        # 复用公共方法的事务体不合适（它会再开 edit）；这里直接调用内部逻辑：
        at = self._at(payload)
        actor = self._actor(payload)
        if not order.get("departure_confirmed"):
            return {"ok": False, "message": "该单尚未确认实际出航，不能核销返航"}
        return_at = str(payload.get("actual_return_at") or at)
        for permit in order.get("permits", []):
            if permit.get("status") == "在途":
                permit["status"] = "已关闭"
                permit["closed_at"] = at
        order["actual_return_at"] = return_at
        order["status"] = "已闭环"
        self._complete_todos_by_ref(order, "", f"已确认返航 {return_at}，在途许可核销关闭", at,
                                   also_types=("出航后高浪·返航核实", "签出受理核验", "海况限航结论"))
        self._append_event(order, "确认返航核销", f"确认实际返航 {return_at}，在途许可关闭。", actor=actor, at=at)
        return {"ok": True, "message": "返航已确认，复核单闭环", "order": self.detail(order)}

    def _depart_now(self, order: dict[str, Any]) -> dict[str, Any]:
        return self._departure_report_locked(order, {"report_type": "departed", "actual_departure_at": now_str()})

    def _departure_report_locked(self, order: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        # 公共 departure_report 在新事务里；通用动作已在事务中，这里内联核心分支。
        at = self._at(payload)
        actual_raw = str(payload.get("actual_departure_at") or now_str()).replace("T", " ")
        actual_dt = parse_dt(actual_raw)
        if actual_dt is None:
            return {"ok": False, "message": "实际出航时间格式无效"}
        actual_at = fmt_dt(actual_dt)
        report = {
            "report_no": f"DEP-{datetime.now():%Y%m%d%H%M%S}-{len(order.get('departure_reports', [])) + 1}",
            "client_request_id": payload.get("client_request_id") or f"CAP-DEP-{datetime.now():%H%M%S}",
            "report_type": "departed",
            "actual_departure_at": actual_at,
            "reported_at": at,
            "channel": payload.get("channel") or "通用动作上报",
            "captain": payload.get("captain") or order.get("船长") or "",
            "note": payload.get("note") or "通用动作登记实际出航",
        }
        order.setdefault("departure_reports", []).append(report)
        order["actual_departure_at"] = actual_at
        order["departure_reported_at"] = at
        order["departure_confirmed"] = True
        order["captain_departure_state"] = "已确认出航"
        order["status"] = "已出航"
        for permit in order.get("permits", []):
            if permit.get("status") == "已签发":
                permit["status"] = "在途"
                permit["departed_at"] = actual_at
        self._append_event(order, "实际出航回报", f"登记实际出航时间 {actual_at}。",
                           actor=report["captain"] or "船长", at=at)
        self._reconcile_order_locked(order, at, actor="出航回报触发核验")
        return {"ok": True, "message": f"已确认实际出航时间 {actual_at}", "order": self.detail(order)}

    def _confirm_latest_pending(self, order: dict[str, Any]) -> dict[str, Any]:
        pending = [o for o in order.get("observations", []) if o.get("status") == "待确认"]
        if not pending:
            return {"ok": False, "message": "本单没有待确认的观测"}
        obs_id = pending[-1].get("obs_id")
        # 确认动作需要跨所有副本更新；直接在当前事务内处理
        at = now_str()
        segment_no = order.get("segment_no")
        orders = store.rows(self.MODULE)
        for owner in orders:
            for obs in owner.get("observations", []):
                if str(obs.get("obs_id")) == str(obs_id):
                    obs["status"] = "已确认"
                    obs["confirmed_at"] = at
        target = pending[-1]
        self._mirror_env_locked(target)
        actions = self._reconcile_segment_locked(orders, segment_no or "", at, actor="值班调度确认")
        return {"ok": True, "message": f"观测 {obs_id} 已确认并重新核验", "order": self.detail(order), "reconciled": actions}
