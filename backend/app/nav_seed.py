"""限航复核单场景种子数据。

围绕题面给出的同一条时间线组织：
- 2026-12-05 19:00 计划出航；18:30 已确认浪高 2.4m；18:50 迟到补录实测 1.2m 待受理；
  船长签出请求与补录观测同时排队，页面必须给出“能否继续 + 负责核实人”。
- 另一单演示船长已接受低浪许可但未实际出航，调度收到同航段高浪更正、两端再联网后收回签出资格。
- 还有已确认出航后补录高浪（转返航核实，不得重置为待出航）、在途许可未关闭拦截、正常放行各一单。

每条复核单是一个聚合根，内嵌：海况观测 observations、开航许可 permits、
签出申请 signout_requests、调度待办 todos、事件流水 events。
"""
from __future__ import annotations

from typing import Any

# 既定限航标准：浪高阈值 2.0m，按航段监测区独立判定。
WAVE_LIMIT_M = 2.0
RESTRICTION_STANDARD = (
    "《海洋牧场作业船舶限航管理规定》（2026版）第4.2条："
    "单一航段所属监测区的已确认浪高达到或超过2.0m时，尚未实际出航的作业船舶不得签出；"
    "限航按航段监测区独立判定，其他监测区海况平静不得作为本航段放行依据；"
    "出航后的观测不得追溯充当本次派航依据。"
)
DEFAULT_DISPATCHER = "周海峰"
DEFAULT_DISPATCHER_ROLE = "当班调度（值班员）"


def _obs(
    obs_id: str,
    *,
    segment_no: str,
    monitor_area: str,
    sampled_at: str,
    recorded_at: str,
    wave: float,
    status: str,
    recorder: str,
    source: str,
    note: str,
    wind: str = "3级",
    confirmed_at: str | None = None,
) -> dict[str, Any]:
    return {
        "obs_id": obs_id,
        "segment_no": segment_no,
        "monitor_area": monitor_area,
        "sampled_at": sampled_at,        # 采样时刻
        "recorded_at": recorded_at,      # 录入时间
        "confirmed_at": confirmed_at,    # 确认受理时间
        "wave_height_m": wave,
        "wave_height": f"{wave:g}m",
        "wind_level": wind,
        "recorder": recorder,
        "source": source,
        "status": status,
        "note": note,
    }


NAV_REVIEW_ROWS: list[dict[str, Any]] = [
    # ============================================================
    # 单1：19:00 碰撞单 —— 18:30 高浪已确认 2.4m，18:50 低浪补录 1.2m 待受理，
    # 船长签出请求同在待受理队列。当前结论：签出不能继续，负责人周海峰。
    # ============================================================
    {
        "id": 1,
        "review_no": "XH-20261205-001",
        "status": "签出待受理",
        "pending": True,
        "abnormal": True,
        "created_at": "2026-12-05 18:20",
        "updated_at": "2026-12-05 18:59",
        "segment_no": "SEG-20261205-N01",
        "segment_name": "北监测区—东礁作业点航段",
        "monitor_area": "北监测区",
        "area_code": "N-01",
        "ship_schedule_id": 3,
        "船名": "海丰3号",
        "船号": "MINYU-08003",
        "船长": "陈船长",
        "作业类型": "收获运输",
        "planned_departure_at": "2026-12-05 19:00",
        "actual_departure_at": None,
        "departure_reported_at": None,
        "actual_return_at": None,
        "departure_confirmed": False,
        "captain_departure_state": "未回报",
        "wave_limit_m": WAVE_LIMIT_M,
        "restriction_standard": RESTRICTION_STANDARD,
        "duty_dispatcher": DEFAULT_DISPATCHER,
        "verifier_role": DEFAULT_DISPATCHER_ROLE,
        "verdict": "限航",
        "verdict_reason": (
            "出航前最新已确认观测为 18:30 采样、18:31 录入的浪高 2.4m，"
            "已达到 2.0m 限航阈值；18:50 实测 1.2m 为迟到补录且尚未确认受理，"
            "不能作为放行依据。该笔 19:00 签出当前不能继续。"
        ),
        "controlling_obs_id": "OBS-N01-1830",
        "remark": "题面主场景：18:50 补录与 19:00 签出相遇，等待值班调度核验。",
        "observations": [
            _obs(
                "OBS-N01-1830",
                segment_no="SEG-20261205-N01",
                monitor_area="北监测区",
                sampled_at="2026-12-05 18:30",
                recorded_at="2026-12-05 18:31",
                confirmed_at="2026-12-05 18:33",
                wave=2.4,
                wind="7级",
                status="已确认",
                recorder="黄志强",
                source="例行观测",
                note="18:30 例行采样，浪高超过 2.0m 限航阈值，系统同步限航结论到调度待办。",
            ),
            _obs(
                "OBS-N01-1850",
                segment_no="SEG-20261205-N01",
                monitor_area="北监测区",
                sampled_at="2026-12-05 18:50",
                recorded_at="2026-12-05 18:58",
                wave=1.2,
                wind="4级",
                status="待确认",
                recorder="刘大勇",
                source="迟到补录",
                note="18:50 现场实测 1.2m，录入时已临近 19:00 签出；属迟到补录，等待值班调度受理核验。",
            ),
        ],
        "permits": [],
        "signout_requests": [
            {
                "request_no": "SO-20261205-001",
                "client_request_id": "CAP-SO-20261205-001",
                "requested_at": "2026-12-05 18:59",
                "channel": "船载终端",
                "captain": "陈船长",
                "status": "待受理",
                "note": "19:00 计划出航前的签出请求；首次提交后响应链路中断，终端将携带同一请求ID重试并查询原申请。",
                "attempts": 1,
                "replayed": False,
                "accepted_at": None,
                "accepted_by": None,
                "decision": None,
            }
        ],
        "todos": [
            {
                "todo_no": "DB-20261205-001",
                "type": "签出受理核验",
                "title": "19:00 签出受阻：北监测区 18:30 浪高 2.4m≥2.0m，需核验 18:50 补录 1.2m",
                "assignee": DEFAULT_DISPATCHER,
                "role": DEFAULT_DISPATCHER_ROLE,
                "status": "待处理",
                "priority": "高",
                "created_at": "2026-12-05 18:59",
                "ref": "SO-20261205-001",
                "review_no": "XH-20261205-001",
                "segment_no": "SEG-20261205-N01",
                "detail": (
                    "陈船长签出请求 SO-20261205-001 待受理。当前已确认依据为 18:30 的 2.4m，"
                    "按标准不得签出；18:50 的 1.2m 补录尚未确认。请当班调度周海峰核验补录观测"
                    "（仪器、采样位置与时间），确认后重新复核再决定受理签出或办理延后。"
                ),
            },
            {
                "todo_no": "DB-20261205-002",
                "type": "海况限航结论",
                "title": "北监测区浪高 2.4m 触发限航，XH-20261205-001 出航窗口需复核",
                "assignee": DEFAULT_DISPATCHER,
                "role": DEFAULT_DISPATCHER_ROLE,
                "status": "待处理",
                "priority": "高",
                "created_at": "2026-12-05 18:33",
                "ref": "OBS-N01-1830",
                "review_no": "XH-20261205-001",
                "segment_no": "SEG-20261205-N01",
                "detail": "环境观测 OBS-N01-1830 确认后自动同步限航结论：浪高 2.4m≥2.0m，该航段未实际出航船舶不得签出。",
            },
        ],
        "events": [
            {"at": "2026-12-05 18:20", "actor": "周海峰（当班调度）", "type": "创建复核单", "detail": "按 19:00 计划出航创建限航复核单，适用浪高阈值 2.0m 与既定限航标准。"},
            {"at": "2026-12-05 18:31", "actor": "黄志强", "type": "观测录入", "detail": "录入北监测区 18:30 采样浪高 2.4m（OBS-N01-1830）。"},
            {"at": "2026-12-05 18:33", "actor": "周海峰（当班调度）", "type": "观测确认", "detail": "OBS-N01-1830 确认；系统判定限航并同步调度待办 DB-20261205-002。"},
            {"at": "2026-12-05 18:58", "actor": "刘大勇", "type": "补录观测", "detail": "迟到补录 18:50 实测浪高 1.2m（OBS-N01-1850），状态待确认，等待受理核验。"},
            {"at": "2026-12-05 18:59", "actor": "陈船长（船载终端）", "type": "签出申请", "detail": "提交签出申请 SO-20261205-001（请求ID CAP-SO-20261205-001）；响应丢失，终端可断线重试并查询原申请。"},
        ],
    },
    # ============================================================
    # 单2：低浪许可已被船长接受、未实际出航；同航段高浪更正到达，
    # 两端再联网后签出资格被收回，需船长先回报实际出航状态。
    # 另有东监测区 0.6m 平静读数，不得影响南监测区航段判定。
    # ============================================================
    {
        "id": 2,
        "review_no": "XH-20261205-002",
        "status": "许可已收回",
        "pending": True,
        "abnormal": True,
        "created_at": "2026-12-05 17:10",
        "updated_at": "2026-12-05 19:05",
        "segment_no": "SEG-20261205-S02",
        "segment_name": "南监测区—南屿养殖区航段",
        "monitor_area": "南监测区",
        "area_code": "S-02",
        "ship_schedule_id": 2,
        "船名": "海丰2号",
        "船号": "MINYU-08002",
        "船长": "林船长",
        "作业类型": "巡塘检查",
        "planned_departure_at": "2026-12-05 19:30",
        "actual_departure_at": None,
        "departure_reported_at": None,
        "actual_return_at": None,
        "departure_confirmed": False,
        "captain_departure_state": "未回报",
        "wave_limit_m": WAVE_LIMIT_M,
        "restriction_standard": RESTRICTION_STANDARD,
        "duty_dispatcher": DEFAULT_DISPATCHER,
        "verifier_role": DEFAULT_DISPATCHER_ROLE,
        "verdict": "限航",
        "verdict_reason": (
            "许可基于 17:20 已确认低浪 1.2m 签发；18:10 同航段高浪更正 2.4m 于 18:50 确认，"
            "且船长尚未回报实际出航，签出资格已收回。东监测区 0.6m 的平静读数与本航段无关。"
        ),
        "controlling_obs_id": "OBS-S02-1810-CORR",
        "remark": "题面第二段：船长已接受低浪许可但未出航，高浪更正后两端再联网的对账场景。",
        "observations": [
            _obs(
                "OBS-S02-1720",
                segment_no="SEG-20261205-S02",
                monitor_area="南监测区",
                sampled_at="2026-12-05 17:20",
                recorded_at="2026-12-05 17:24",
                confirmed_at="2026-12-05 17:26",
                wave=1.2,
                wind="4级",
                status="已确认",
                recorder="黄志强",
                source="例行观测",
                note="低浪读数，作为 17:35 签发开航许可 XK-20261205-002 的复核依据。",
            ),
            _obs(
                "OBS-S02-1810-CORR",
                segment_no="SEG-20261205-S02",
                monitor_area="南监测区",
                sampled_at="2026-12-05 18:10",
                recorded_at="2026-12-05 18:46",
                confirmed_at="2026-12-05 18:50",
                wave=2.4,
                wind="7级",
                status="已确认",
                recorder="刘大勇",
                source="高浪更正",
                note="同航段高浪更正：18:10 实测浪高 2.4m；录入较晚，确认后触发许可收回。",
            ),
            _obs(
                "OBS-E03-1840",
                segment_no="SEG-20261205-E03",
                monitor_area="东监测区",
                sampled_at="2026-12-05 18:40",
                recorded_at="2026-12-05 18:44",
                confirmed_at="2026-12-05 18:46",
                wave=0.6,
                wind="2级",
                status="已确认",
                recorder="周洋",
                source="例行观测",
                note="东监测区平静读数；监测区不同，不能用于放行南监测区 S02 航段。",
            ),
        ],
        "permits": [
            {
                "permit_no": "XK-20261205-002",
                "status": "已收回",
                "issued_at": "2026-12-05 17:35",
                "issued_by": "周海峰（当班调度）",
                "based_on_obs_id": "OBS-S02-1720",
                "captain_accepted_at": "2026-12-05 17:40",
                "captain_accepted_by": "林船长（船载终端领取复核单）",
                "revoked_at": "2026-12-05 19:05",
                "revoked_by": "周海峰（两端联网同步后核验收回）",
                "revoke_reason": "同航段 18:10 高浪更正 2.4m≥2.0m，船长尚未回报实际出航，收回签出资格。",
                "closed_at": None,
            }
        ],
        "signout_requests": [],
        "todos": [
            {
                "todo_no": "DB-20261205-003",
                "type": "高浪更正·收回签出资格",
                "title": "南监测区高浪更正 2.4m：林船长签出资格 XK-20261205-002 已收回，需先核实是否已实际出航",
                "assignee": DEFAULT_DISPATCHER,
                "role": DEFAULT_DISPATCHER_ROLE,
                "status": "待处理",
                "priority": "高",
                "created_at": "2026-12-05 19:05",
                "ref": "XK-20261205-002",
                "review_no": "XH-20261205-002",
                "segment_no": "SEG-20261205-S02",
                "detail": (
                    "两端重新联网同步后：许可 XK-20261205-002 已收回，船长端签出资格失效。"
                    "系统未收到林船长的实际出航回执，不得把无回执当成已出航。"
                    "请周海峰先联系船长回报实际出航状态：若仍在港则办理延后；"
                    "若船长确认已实际出航，则立即转返航核实流程。"
                ),
            },
            {
                "todo_no": "DB-20261205-004",
                "type": "海况限航结论",
                "title": "南监测区高浪更正 2.4m 触发限航，XH-20261205-002 许可需收回并重核",
                "assignee": DEFAULT_DISPATCHER,
                "role": DEFAULT_DISPATCHER_ROLE,
                "status": "已处理",
                "priority": "高",
                "created_at": "2026-12-05 18:50",
                "ref": "OBS-S02-1810-CORR",
                "review_no": "XH-20261205-002",
                "segment_no": "SEG-20261205-S02",
                "detail": "高浪更正确认后生成限航结论；19:05 两端联网同步完成许可收回，转入 DB-20261205-003 跟踪船长出航状态。",
                "completed_at": "2026-12-05 19:05",
                "complete_result": "已收回许可 XK-20261205-002 并生成船长状态核实待办。",
            },
        ],
        "events": [
            {"at": "2026-12-05 17:10", "actor": "周海峰（当班调度）", "type": "创建复核单", "detail": "为海丰2号 19:30 南监测区航段创建限航复核单。"},
            {"at": "2026-12-05 17:26", "actor": "周海峰（当班调度）", "type": "复核通过", "detail": "17:20 已确认浪高 1.2m<2.0m，航段核验通过。"},
            {"at": "2026-12-05 17:35", "actor": "周海峰（当班调度）", "type": "签发开航许可", "detail": "签发许可 XK-20261205-002（两个动作之调度许可）。"},
            {"at": "2026-12-05 17:40", "actor": "林船长（船载终端）", "type": "船长领取许可", "detail": "林船长在船端领取并接受复核单/许可；随后船上进入离线状态，未回报实际出航时间。"},
            {"at": "2026-12-05 18:46", "actor": "刘大勇", "type": "高浪更正录入", "detail": "录入同航段 18:10 高浪更正 2.4m（OBS-S02-1810-CORR）。"},
            {"at": "2026-12-05 18:50", "actor": "周海峰（当班调度）", "type": "观测确认", "detail": "高浪更正确认，限航结论同步调度待办 DB-20261205-004。"},
            {"at": "2026-12-05 19:05", "actor": "系统·联网同步", "type": "收回签出资格", "detail": "两端再联网对账：船长未回报实际出航，自动收回许可 XK-20261205-002，生成待办 DB-20261205-003 由周海峰核实船长实际状态。"},
        ],
    },
    # ============================================================
    # 单3：已确认出航后补录高浪 —— 不得重置为待出航，转当班调度核实返航。
    # 该单许可处于“在途”且未关闭，同时构成海丰1号新航段（单4）的在途许可拦截。
    # ============================================================
    {
        "id": 3,
        "review_no": "XH-20261205-003",
        "status": "返航核实中",
        "pending": True,
        "abnormal": True,
        "created_at": "2026-12-05 07:10",
        "updated_at": "2026-12-05 10:10",
        "segment_no": "SEG-20261205-W03",
        "segment_name": "西监测区—西栅作业航段",
        "monitor_area": "西监测区",
        "area_code": "W-03",
        "ship_schedule_id": 1,
        "船名": "海丰1号",
        "船号": "MINYU-08001",
        "船长": "陈船长",
        "作业类型": "投喂运输",
        "planned_departure_at": "2026-12-05 08:00",
        "actual_departure_at": "2026-12-05 08:05",
        "departure_reported_at": "2026-12-05 08:06",
        "departure_report_request_id": "CAP-DEP-20261205-003",
        "actual_return_at": None,
        "departure_confirmed": True,
        "captain_departure_state": "已确认出航",
        "wave_limit_m": WAVE_LIMIT_M,
        "restriction_standard": RESTRICTION_STANDARD,
        "duty_dispatcher": DEFAULT_DISPATCHER,
        "verifier_role": DEFAULT_DISPATCHER_ROLE,
        "verdict": "限航",
        "verdict_reason": (
            "本次派航依据为出航前 07:30 已确认浪高 0.8m；09:20 采样、10:05 录入的 2.6m "
            "发生在 08:05 实际出航之后，不得追溯充当派航依据。船舶已确认出航，状态保持已出航，"
            "高浪交当班调度核实返航安排。"
        ),
        "controlling_obs_id": "OBS-W03-0730",
        "remark": "题面规则：已确认出航的船不能因补录观测被重置成待出航。",
        "observations": [
            _obs(
                "OBS-W03-0730",
                segment_no="SEG-20261205-W03",
                monitor_area="西监测区",
                sampled_at="2026-12-05 07:30",
                recorded_at="2026-12-05 07:34",
                confirmed_at="2026-12-05 07:36",
                wave=0.8,
                wind="3级",
                status="已确认",
                recorder="黄志强",
                source="例行观测",
                note="出航前已确认低浪，本次派航的有效依据。",
            ),
            _obs(
                "OBS-W03-0920-BACKFILL",
                segment_no="SEG-20261205-W03",
                monitor_area="西监测区",
                sampled_at="2026-12-05 09:20",
                recorded_at="2026-12-05 10:05",
                confirmed_at="2026-12-05 10:10",
                wave=2.6,
                wind="8级",
                status="已确认",
                recorder="刘大勇",
                source="出航后补录",
                note="采样时刻晚于 08:05 实际出航；不追溯为派航依据，触发返航核实。",
            ),
        ],
        "permits": [
            {
                "permit_no": "XK-20261205-003",
                "status": "在途",
                "issued_at": "2026-12-05 07:40",
                "issued_by": "周海峰（当班调度）",
                "based_on_obs_id": "OBS-W03-0730",
                "captain_accepted_at": "2026-12-05 07:45",
                "captain_accepted_by": "陈船长",
                "revoked_at": None,
                "revoked_by": None,
                "revoke_reason": None,
                "closed_at": None,
            }
        ],
        "signout_requests": [
            {
                "request_no": "SO-20261205-003",
                "client_request_id": "CAP-SO-20261205-003",
                "requested_at": "2026-12-05 08:02",
                "channel": "船载终端",
                "captain": "陈船长",
                "status": "已受理",
                "note": "出航前签出，海况核验通过后受理。",
                "attempts": 1,
                "replayed": False,
                "accepted_at": "2026-12-05 08:03",
                "accepted_by": "周海峰（当班调度）",
                "decision": "通过：出航前已确认浪高 0.8m<2.0m，且无未关闭在途许可。",
            }
        ],
        "todos": [
            {
                "todo_no": "DB-20261205-005",
                "type": "出航后高浪·返航核实",
                "title": "海丰1号 08:05 已出航，西监测区 09:20 补录浪高 2.6m，需核实返航安排",
                "assignee": DEFAULT_DISPATCHER,
                "role": DEFAULT_DISPATCHER_ROLE,
                "status": "待处理",
                "priority": "高",
                "created_at": "2026-12-05 10:10",
                "ref": "OBS-W03-0920-BACKFILL",
                "review_no": "XH-20261205-003",
                "segment_no": "SEG-20261205-W03",
                "detail": (
                    "船舶已确认实际出航，不得因补录高浪重置为待出航。请周海峰联系陈船长确认船位与返航计划，"
                    "必要时指令就近锚泊或延迟返航；返航核销后关闭在途许可 XK-20261205-003。"
                ),
            }
        ],
        "events": [
            {"at": "2026-12-05 07:10", "actor": "周海峰（当班调度）", "type": "创建复核单", "detail": "为海丰1号 08:00 西监测区航段创建限航复核单。"},
            {"at": "2026-12-05 07:36", "actor": "周海峰（当班调度）", "type": "复核通过", "detail": "07:30 已确认浪高 0.8m<2.0m。"},
            {"at": "2026-12-05 07:40", "actor": "周海峰（当班调度）", "type": "签发开航许可", "detail": "签发许可 XK-20261205-003。"},
            {"at": "2026-12-05 08:03", "actor": "周海峰（当班调度）", "type": "受理签出", "detail": "受理签出申请 SO-20261205-003。"},
            {"at": "2026-12-05 08:06", "actor": "陈船长（离线补报）", "type": "实际出航回报", "detail": "船上依据已领取的复核单 XH-20261205-003 上报实际出航时间 08:05（请求ID CAP-DEP-20261205-003），出航回执确认。"},
            {"at": "2026-12-05 10:10", "actor": "刘大勇/系统", "type": "出航后补录高浪", "detail": "09:20 采样 2.6m 确认；判定为出航后观测不追溯派航依据，订单转“返航核实中”并生成待办 DB-20261205-005。"},
        ],
    },
    # ============================================================
    # 单4：海丰1号次日新航段复核 —— 海况平静，但同船尚有未关闭在途许可 XK-...-003，
    # 校验“尚未关闭的在途许可”并拦截签发。
    # ============================================================
    {
        "id": 4,
        "review_no": "XH-20261205-004",
        "status": "待复核",
        "pending": True,
        "abnormal": False,
        "created_at": "2026-12-05 19:50",
        "updated_at": "2026-12-05 19:50",
        "segment_no": "SEG-20261206-E04",
        "segment_name": "东监测区—东沙作业点航段（次日早班）",
        "monitor_area": "东监测区",
        "area_code": "E-04",
        "ship_schedule_id": 1,
        "船名": "海丰1号",
        "船号": "MINYU-08001",
        "船长": "陈船长",
        "作业类型": "次日养殖物资运输",
        "planned_departure_at": "2026-12-06 06:00",
        "actual_departure_at": None,
        "departure_reported_at": None,
        "actual_return_at": None,
        "departure_confirmed": False,
        "captain_departure_state": "未回报",
        "wave_limit_m": WAVE_LIMIT_M,
        "restriction_standard": RESTRICTION_STANDARD,
        "duty_dispatcher": DEFAULT_DISPATCHER,
        "verifier_role": DEFAULT_DISPATCHER_ROLE,
        "verdict": "待复核",
        "verdict_reason": "东监测区 19:40 已确认浪高 0.9m 低于阈值；但海丰1号尚有在途许可 XK-20261205-003 未核销返航，需先关闭在途许可。",
        "controlling_obs_id": "OBS-E04-1940",
        "remark": "演示在途许可校验：海况合格也不能给同一艘船重复开航。",
        "observations": [
            _obs(
                "OBS-E04-1940",
                segment_no="SEG-20261206-E04",
                monitor_area="东监测区",
                sampled_at="2026-12-05 19:40",
                recorded_at="2026-12-05 19:45",
                confirmed_at="2026-12-05 19:48",
                wave=0.9,
                wind="3级",
                status="已确认",
                recorder="黄志强",
                source="例行观测",
                note="次日早班航段前置观测，浪高合格。",
            )
        ],
        "permits": [],
        "signout_requests": [],
        "todos": [
            {
                "todo_no": "DB-20261205-006",
                "type": "在途许可未关闭",
                "title": "海丰1号尚有在途许可 XK-20261205-003 未核销，XH-20261205-004 暂不能签发",
                "assignee": DEFAULT_DISPATCHER,
                "role": DEFAULT_DISPATCHER_ROLE,
                "status": "待处理",
                "priority": "中",
                "created_at": "2026-12-05 19:50",
                "ref": "XK-20261205-003",
                "review_no": "XH-20261205-004",
                "segment_no": "SEG-20261206-E04",
                "detail": "同一船号 MINYU-08001 的许可 XK-20261205-003 状态为在途（XH-20261205-003 返航核实中）。请周海峰核实返航并核销后，再办理本单出航。",
            }
        ],
        "events": [
            {"at": "2026-12-05 19:50", "actor": "周海峰（当班调度）", "type": "创建复核单", "detail": "为海丰1号次日 06:00 东监测区航段创建复核单；系统提示同船存在未关闭在途许可。"},
        ],
    },
    # ============================================================
    # 单5：正常放行链路 —— 低浪复核通过、许可已签发、签出已受理，
    # 等待船长实际出航回报（用于对照与正向操作演示）。
    # ============================================================
    {
        "id": 5,
        "review_no": "XH-20261205-005",
        "status": "签出已受理",
        "pending": True,
        "abnormal": False,
        "created_at": "2026-12-05 18:50",
        "updated_at": "2026-12-05 19:22",
        "segment_no": "SEG-20261205-S05",
        "segment_name": "南监测区—南湾作业航段",
        "monitor_area": "南监测区",
        "area_code": "S-05",
        "ship_schedule_id": None,
        "船名": "海丰4号",
        "船号": "MINYU-08004",
        "船长": "王建国",
        "作业类型": "饲料运输",
        "planned_departure_at": "2026-12-05 20:30",
        "actual_departure_at": None,
        "departure_reported_at": None,
        "actual_return_at": None,
        "departure_confirmed": False,
        "captain_departure_state": "未回报",
        "wave_limit_m": WAVE_LIMIT_M,
        "restriction_standard": RESTRICTION_STANDARD,
        "duty_dispatcher": DEFAULT_DISPATCHER,
        "verifier_role": DEFAULT_DISPATCHER_ROLE,
        "verdict": "可出航",
        "verdict_reason": "19:00 采样、19:08 确认浪高 1.0m<2.0m；无未关闭在途许可；复核通过。",
        "controlling_obs_id": "OBS-S05-1900",
        "remark": "正向链路：调度许可与船长签出是两个动作，实际出航时间仍以船长回执为准。",
        "observations": [
            _obs(
                "OBS-S05-1900",
                segment_no="SEG-20261205-S05",
                monitor_area="南监测区",
                sampled_at="2026-12-05 19:00",
                recorded_at="2026-12-05 19:05",
                confirmed_at="2026-12-05 19:08",
                wave=1.0,
                wind="3级",
                status="已确认",
                recorder="黄志强",
                source="例行观测",
                note="浪高合格，作为复核与签发依据。",
            )
        ],
        "permits": [
            {
                "permit_no": "XK-20261205-005",
                "status": "已签发",
                "issued_at": "2026-12-05 19:15",
                "issued_by": "周海峰（当班调度）",
                "based_on_obs_id": "OBS-S05-1900",
                "captain_accepted_at": "2026-12-05 19:18",
                "captain_accepted_by": "王建国（船载终端）",
                "revoked_at": None,
                "revoked_by": None,
                "revoke_reason": None,
                "closed_at": None,
            }
        ],
        "signout_requests": [
            {
                "request_no": "SO-20261205-005",
                "client_request_id": "CAP-SO-20261205-005",
                "requested_at": "2026-12-05 19:20",
                "channel": "船载终端",
                "captain": "王建国",
                "status": "已受理",
                "note": "海况合格，签出受理通过；等待船长上报实际出航时间。",
                "attempts": 1,
                "replayed": False,
                "accepted_at": "2026-12-05 19:22",
                "accepted_by": "周海峰（当班调度）",
                "decision": "通过：出航前已确认浪高 1.0m<2.0m，在途许可校验通过。",
            }
        ],
        "todos": [],
        "events": [
            {"at": "2026-12-05 18:50", "actor": "周海峰（当班调度）", "type": "创建复核单", "detail": "为海丰4号 20:30 南监测区航段创建限航复核单。"},
            {"at": "2026-12-05 19:08", "actor": "周海峰（当班调度）", "type": "观测确认", "detail": "OBS-S05-1900 确认浪高 1.0m。"},
            {"at": "2026-12-05 19:12", "actor": "周海峰（当班调度）", "type": "复核通过", "detail": "浪高阈值与在途许可校验均通过。"},
            {"at": "2026-12-05 19:15", "actor": "周海峰（当班调度）", "type": "签发开航许可", "detail": "签发许可 XK-20261205-005（调度动作）。"},
            {"at": "2026-12-05 19:18", "actor": "王建国（船长）", "type": "船长领取许可", "detail": "船端已领取复核单与许可。"},
            {"at": "2026-12-05 19:22", "actor": "周海峰（当班调度）", "type": "受理签出", "detail": "受理签出申请 SO-20261205-005（船长签出动作的受理）；实际出航时间待船长回执。"},
        ],
    },
]


# 同步进通用“环境观测”模块的场景观测（带限航复核扩展字段），
# 使环境观测页面与限航复核单共用同一批海况事实。
NAV_ENV_ROWS: list[dict[str, Any]] = [
    {
        "id": 6, "status": "已确认", "pending": False, "abnormal": True,
        "观测日期": "2026-12-05", "气温": "19.0℃", "海风等级": "7级",
        "浪高": "2.4m", "降水量": "0mm", "记录员": "黄志强",
        "对养殖影响": "大风浪，暂停出海作业",
        "采样时刻": "2026-12-05 18:30", "录入时间": "2026-12-05 18:31",
        "监测区": "北监测区", "航段编号": "SEG-20261205-N01",
        "来源": "限航复核单同步", "nav_obs_id": "OBS-N01-1830",
        "备注": "XH-20261205-001 控制观测，触发 2.0m 限航",
    },
    {
        "id": 7, "status": "待确认", "pending": True, "abnormal": False,
        "观测日期": "2026-12-05", "气温": "19.5℃", "海风等级": "4级",
        "浪高": "1.2m", "降水量": "0mm", "记录员": "刘大勇",
        "对养殖影响": "海况一般，注意安全作业",
        "采样时刻": "2026-12-05 18:50", "录入时间": "2026-12-05 18:58",
        "监测区": "北监测区", "航段编号": "SEG-20261205-N01",
        "来源": "限航复核单同步（迟到补录）", "nav_obs_id": "OBS-N01-1850",
        "备注": "18:50 实测补录，等待值班调度核验确认",
    },
    {
        "id": 8, "status": "已确认", "pending": False, "abnormal": False,
        "观测日期": "2026-12-05", "气温": "20.0℃", "海风等级": "4级",
        "浪高": "1.2m", "降水量": "0mm", "记录员": "黄志强",
        "对养殖影响": "海况一般，注意安全作业",
        "采样时刻": "2026-12-05 17:20", "录入时间": "2026-12-05 17:24",
        "监测区": "南监测区", "航段编号": "SEG-20261205-S02",
        "来源": "限航复核单同步", "nav_obs_id": "OBS-S02-1720",
        "备注": "XH-20261205-002 低浪许可依据",
    },
    {
        "id": 9, "status": "已确认", "pending": False, "abnormal": True,
        "观测日期": "2026-12-05", "气温": "18.5℃", "海风等级": "7级",
        "浪高": "2.4m", "降水量": "0mm", "记录员": "刘大勇",
        "对养殖影响": "大风浪，暂停出海作业",
        "采样时刻": "2026-12-05 18:10", "录入时间": "2026-12-05 18:46",
        "监测区": "南监测区", "航段编号": "SEG-20261205-S02",
        "来源": "限航复核单同步（高浪更正）", "nav_obs_id": "OBS-S02-1810-CORR",
        "备注": "同航段高浪更正，收回 XK-20261205-002 签出资格",
    },
    {
        "id": 10, "status": "已确认", "pending": False, "abnormal": False,
        "观测日期": "2026-12-05", "气温": "21.0℃", "海风等级": "2级",
        "浪高": "0.6m", "降水量": "0mm", "记录员": "周洋",
        "对养殖影响": "海况良好，正常作业",
        "采样时刻": "2026-12-05 18:40", "录入时间": "2026-12-05 18:44",
        "监测区": "东监测区", "航段编号": "SEG-20261205-E03",
        "来源": "限航复核单同步（其他监测区对照）", "nav_obs_id": "OBS-E03-1840",
        "备注": "其他监测区平静，不能放行南监测区航段",
    },
    {
        "id": 11, "status": "已确认", "pending": False, "abnormal": False,
        "观测日期": "2026-12-05", "气温": "22.0℃", "海风等级": "3级",
        "浪高": "0.8m", "降水量": "0mm", "记录员": "黄志强",
        "对养殖影响": "海况良好，正常作业",
        "采样时刻": "2026-12-05 07:30", "录入时间": "2026-12-05 07:34",
        "监测区": "西监测区", "航段编号": "SEG-20261205-W03",
        "来源": "限航复核单同步", "nav_obs_id": "OBS-W03-0730",
        "备注": "XH-20261205-003 出航前依据",
    },
    {
        "id": 12, "status": "已确认", "pending": False, "abnormal": True,
        "观测日期": "2026-12-05", "气温": "17.0℃", "海风等级": "8级",
        "浪高": "2.6m", "降水量": "12mm", "记录员": "刘大勇",
        "对养殖影响": "大风浪，暂停出海作业",
        "采样时刻": "2026-12-05 09:20", "录入时间": "2026-12-05 10:05",
        "监测区": "西监测区", "航段编号": "SEG-20261205-W03",
        "来源": "限航复核单同步（出航后补录）", "nav_obs_id": "OBS-W03-0920-BACKFILL",
        "备注": "出航后观测，不追溯派航依据，转返航核实",
    },
    {
        "id": 13, "status": "已确认", "pending": False, "abnormal": False,
        "观测日期": "2026-12-05", "气温": "20.5℃", "海风等级": "3级",
        "浪高": "0.9m", "降水量": "0mm", "记录员": "黄志强",
        "对养殖影响": "海况良好，正常作业",
        "采样时刻": "2026-12-05 19:40", "录入时间": "2026-12-05 19:45",
        "监测区": "东监测区", "航段编号": "SEG-20261206-E04",
        "来源": "限航复核单同步", "nav_obs_id": "OBS-E04-1940",
        "备注": "XH-20261205-004 海况合格，受同船在途许可拦截",
    },
    {
        "id": 14, "status": "已确认", "pending": False, "abnormal": False,
        "观测日期": "2026-12-05", "气温": "20.0℃", "海风等级": "3级",
        "浪高": "1.0m", "降水量": "0mm", "记录员": "黄志强",
        "对养殖影响": "海况良好，正常作业",
        "采样时刻": "2026-12-05 19:00", "录入时间": "2026-12-05 19:05",
        "监测区": "南监测区", "航段编号": "SEG-20261205-S05",
        "来源": "限航复核单同步", "nav_obs_id": "OBS-S05-1900",
        "备注": "XH-20261205-005 放行依据",
    },
]

# 当班调度排班，给“负责核实的人”提供排班出处。
NAV_SCHEDULE_ROWS: list[dict[str, Any]] = [
    {
        "id": 6, "status": "已确认", "pending": False, "abnormal": False,
        "值班日期": "2026-12-05", "值班人员": "周海峰", "负责区域": "全部监测区（北/南/东/西）",
        "班次": "夜班", "交接事项": "负责限航复核单受理、签出核验与返航核实；浪高阈值2.0m",
        "督导人": "陈海生", "备注": "题面场景当班调度，限航复核单负责核实人",
    }
]
