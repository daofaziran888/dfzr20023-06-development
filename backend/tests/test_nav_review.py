"""限航复核单业务链路测试 —— 浪高阈值、三时间口径、签出/许可分离、断线重试、离线回报。"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class NavReviewScenarioTests(unittest.TestCase):
    """每个用例使用独立的临时数据库，避免种子状态被其他用例污染。"""

    app = None
    store = None
    client: TestClient = None
    _class_tmp: tempfile.TemporaryDirectory | None = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._class_tmp = tempfile.TemporaryDirectory()
        db_path = str(Path(cls._class_tmp.name) / "class.sqlite3")
        with patch.dict(os.environ, {"WORKBENCH_DB": db_path}):
            from app.main import app
            from app.store import store

            cls.app = app
            cls.store = store
            cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._class_tmp is not None:
            cls._class_tmp.cleanup()

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        db_path = str(Path(self.tmp.name) / "case.sqlite3")
        self.store.reopen(db_path)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # ---------------- 种子与基础契约 ----------------

    def test_01_seed_orders_and_generic_module(self) -> None:
        resp = self.client.get("/api/nav_review/orders")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["total"], 5)
        nos = {item["review_no"] for item in data["items"]}
        self.assertIn("XH-20261205-001", nos)
        self.assertIn("XH-20261205-002", nos)
        self.assertIn("XH-20261205-003", nos)
        self.assertIn("XH-20261205-004", nos)
        self.assertIn("XH-20261205-005", nos)

        generic = self.client.get("/api/nav_review").json()
        self.assertEqual(generic["total"], 5)
        health = self.client.get("/api/health").json()
        self.assertGreaterEqual(health["modules"], 21)

        meta = self.client.get("/api/nav_review/meta").json()
        self.assertEqual(meta["wave_limit_m"], 2.0)
        self.assertIn("2.0m", meta["standard"])

    def test_02_env_observe_seed_mirror_extended(self) -> None:
        data = self.client.get("/api/env_observe?size=200").json()
        self.assertEqual(data["total"], 14)
        flagged = {r.get("nav_obs_id"): r for r in data["items"] if r.get("nav_obs_id")}
        self.assertIn("OBS-N01-1830", flagged)
        self.assertEqual(flagged["OBS-N01-1830"]["浪高"], "2.4m")
        self.assertEqual(flagged["OBS-N01-1850"]["status"], "待确认")
        self.assertEqual(flagged["OBS-N01-1850"]["采样时刻"], "2026-12-05 18:50")
        self.assertEqual(flagged["OBS-N01-1850"]["录入时间"], "2026-12-05 18:58")

    # ---------------- 主场景：18:30 高浪 vs 18:50 补录，19:00 签出 ----------------

    def test_03_flagship_signout_blocked_with_verifier(self) -> None:
        detail = self.client.get("/api/nav_review/orders/XH-20261205-001").json()["order"]
        ev = detail["evaluation"]
        self.assertFalse(ev["can_continue_signout"])
        self.assertEqual(ev["sea_verdict"], "限航")
        self.assertEqual(ev["controlling_observation"]["obs_id"], "OBS-N01-1830")
        self.assertEqual(ev["controlling_observation"]["wave_height_m"], 2.4)
        self.assertIn("wave_limit", [b["code"] for b in ev["blockers"]])
        self.assertEqual(ev["responsible"]["name"], "周海峰")
        self.assertIn("不能继续", ev["next_step"])
        self.assertIn("周海峰", ev["next_step"])
        # 待确认的 1.2m 补录不得进入出航依据
        basis_ids = {o["obs_id"] for o in ev["basis_observations"]}
        self.assertIn("OBS-N01-1830", basis_ids)
        self.assertNotIn("OBS-N01-1850", basis_ids)
        pending_ids = {o["obs_id"] for o in ev["pending_observations"]}
        self.assertIn("OBS-N01-1850", pending_ids)

        resp = self.client.post(
            "/api/nav_review/orders/XH-20261205-001/signout-requests/SO-20261205-001/accept",
            json={"at": "2026-12-05 19:00", "actor": "周海峰"},
        )
        data = resp.json()
        self.assertFalse(data["ok"])
        self.assertFalse(data["decision"]["can_continue_signout"])
        self.assertIn("这笔签出不能继续", data["message"])
        self.assertIn("2.4", data["message"])
        self.assertIn("2", data["message"])  # 阈值 2.0
        self.assertIn("周海峰", data["message"])
        self.assertEqual(data["request"]["status"], "受理受阻")

        todos = self.client.get("/api/nav_review/todos").json()["items"]
        db001 = next(t for t in todos if t["todo_no"] == "DB-20261205-001")
        self.assertEqual(db001["assignee"], "周海峰")
        self.assertEqual(db001["status"], "待处理")

    def test_04_confirm_late_backfill_then_accept_but_not_departed(self) -> None:
        # 确认 18:50 的 1.2m 补录
        resp = self.client.post(
            "/api/nav_review/observations/OBS-N01-1850/confirm",
            json={"actor": "周海峰", "at": "2026-12-05 19:10"},
        )
        self.assertTrue(resp.json()["ok"], resp.text)

        detail = self.client.get("/api/nav_review/orders/XH-20261205-001").json()["order"]
        self.assertEqual(detail["controlling_obs_id"], "OBS-N01-1850")
        self.assertTrue(detail["evaluation"]["can_continue_signout"])
        self.assertEqual(detail["verdict"], "可出航")

        # 受理原签出请求
        resp = self.client.post(
            "/api/nav_review/orders/XH-20261205-001/signout-requests/SO-20261205-001/accept",
            json={"at": "2026-12-05 19:12", "actor": "周海峰"},
        )
        data = resp.json()
        self.assertTrue(data["ok"], data["message"])
        self.assertEqual(data["request"]["status"], "已受理")
        self.assertEqual(data["order"]["status"], "签出已受理")
        # 受理签出 != 实际出航：没有出航回执前不得置为已出航
        self.assertFalse(data["order"]["departure_confirmed"])
        self.assertIsNone(data["order"]["actual_departure_at"])
        self.assertEqual(data["order"]["captain_departure_state"], "未回报")

        # 环境观测镜像同步为已确认
        env = self.client.get("/api/env_observe?size=200").json()["items"]
        mirrored = next(e for e in env if e.get("nav_obs_id") == "OBS-N01-1850")
        self.assertEqual(mirrored["status"], "已确认")

    # ---------------- 场景二：低浪许可 → 高浪更正 → 收回资格 ----------------

    def test_05_revoked_permit_area_independence_and_no_receipt(self) -> None:
        detail = self.client.get("/api/nav_review/orders/XH-20261205-002").json()["order"]
        ev = detail["evaluation"]
        self.assertEqual(detail["permits"][0]["status"], "已收回")
        self.assertIn("2.4", detail["permits"][0]["revoke_reason"])
        self.assertFalse(detail["departure_confirmed"])
        self.assertIsNone(detail["actual_departure_at"])
        self.assertEqual(detail["captain_departure_state"], "未回报")
        self.assertEqual(ev["controlling_observation"]["obs_id"], "OBS-S02-1810-CORR")
        self.assertFalse(ev["can_issue_permit"])

        # 东监测区 0.6m 平静读数必须作为“其他监测区”被剔除，不参与本航段
        ignored = {o["obs_id"]: o for o in ev["ignored_other_area"]}
        self.assertIn("OBS-E03-1840", ignored)
        self.assertEqual(ignored["OBS-E03-1840"]["wave_height_m"], 0.6)
        area_check = next(c for c in ev["checks"] if c["code"] == "area")
        self.assertTrue(area_check["passed"])
        self.assertIn("东监测区", area_check["detail"])

        todo = next(
            t for t in self.client.get("/api/nav_review/todos").json()["items"]
            if t["todo_no"] == "DB-20261205-003"
        )
        self.assertEqual(todo["assignee"], "周海峰")
        self.assertEqual(todo["status"], "待处理")
        self.assertIn("实际出航", todo["detail"])

        # 值班调度不能对已收回的许可重复收回
        resp = self.client.post(
            "/api/nav_review/orders/XH-20261205-002/revoke-permit", json={}
        )
        self.assertFalse(resp.json()["ok"])
        self.assertIn("已收回", resp.json()["message"])

        # 船长先回报“仍在港未出航”，单据仍不得记为已出航
        resp = self.client.post(
            "/api/nav_review/orders/XH-20261205-002/departure-report",
            json={"report_type": "in_port", "captain": "林船长", "at": "2026-12-05 19:10"},
        )
        data = resp.json()
        self.assertTrue(data["ok"], data["message"])
        self.assertFalse(data["order"]["departure_confirmed"])
        self.assertEqual(data["order"]["captain_departure_state"], "船长回报未出航")
        self.assertEqual(data["order"]["status"], "许可已收回")

    def test_06_sync_reconcile_is_idempotent(self) -> None:
        first = self.client.post("/api/nav_review/sync", json={"at": "2026-12-05 19:10"}).json()
        self.assertTrue(first["ok"])
        statuses = {o["review_no"]: o["status"] for o in first["orders"]}
        self.assertEqual(statuses["XH-20261205-004"], "在途许可拦截")
        second = self.client.post("/api/nav_review/sync", json={"at": "2026-12-05 19:11"}).json()
        self.assertTrue(second["ok"])
        # 重复同步不得重复生成收回/返航待办
        todos = self.client.get("/api/nav_review/todos").json()["items"]
        revoke_todos = [t for t in todos if t.get("ref") == "XK-20261205-002" and t["status"] == "待处理"]
        self.assertEqual(len(revoke_todos), 1)
        return_todos = [t for t in todos if t.get("ref") == "OBS-W03-0920-BACKFILL"]
        self.assertEqual(len(return_todos), 1)

    # ---------------- 场景三：已出航后高浪不得重置 ----------------

    def test_07_departed_order_post_high_goes_to_return_verification(self) -> None:
        detail = self.client.get("/api/nav_review/orders/XH-20261205-003").json()["order"]
        self.assertTrue(detail["departure_confirmed"])
        self.assertEqual(detail["actual_departure_at"], "2026-12-05 08:05")
        self.assertEqual(detail["status"], "返航核实中")
        ev = detail["evaluation"]
        # 派航依据仍是出航前 0.8m
        self.assertEqual(ev["controlling_observation"]["obs_id"], "OBS-W03-0730")
        self.assertEqual(ev["controlling_observation"]["wave_height_m"], 0.8)
        post_ids = {o["obs_id"] for o in ev["post_departure_observations"]}
        self.assertIn("OBS-W03-0920-BACKFILL", post_ids)
        # 已确认出航的船不能再签发/受理新签出
        self.assertFalse(ev["can_continue_signout"])
        resp = self.client.post(
            "/api/nav_review/orders/XH-20261205-003/permits", json={}
        )
        self.assertFalse(resp.json()["ok"])
        self.assertIn("已确认实际出航", resp.json()["message"])

    # ---------------- 场景四：在途许可拦截与核销 ----------------

    def test_08_open_transit_permit_blocks_then_return_closes(self) -> None:
        blocked = self.client.post(
            "/api/nav_review/orders/XH-20261205-004/permits", json={"actor": "周海峰"}
        ).json()
        self.assertFalse(blocked["ok"])
        self.assertIn("尚未关闭的在途许可", blocked["message"])
        self.assertIn("XK-20261205-003", blocked["message"])

        # 核销海丰1号（单3）返航
        ret = self.client.post(
            "/api/nav_review/orders/XH-20261205-003/confirm-return",
            json={"actual_return_at": "2026-12-05 12:30", "actor": "周海峰"},
        ).json()
        self.assertTrue(ret["ok"], ret["message"])
        o3 = self.client.get("/api/nav_review/orders/XH-20261205-003").json()["order"]
        self.assertEqual(o3["status"], "已闭环")
        self.assertEqual(o3["permits"][0]["status"], "已关闭")

        # 跨单待办 DB-006 自动完成
        todos = self.client.get("/api/nav_review/todos").json()["items"]
        db006 = next(t for t in todos if t["todo_no"] == "DB-20261205-006")
        self.assertEqual(db006["status"], "已完成")

        # 同船新航段现在可以签发
        issued = self.client.post(
            "/api/nav_review/orders/XH-20261205-004/permits", json={"actor": "周海峰"}
        ).json()
        self.assertTrue(issued["ok"], issued["message"])
        self.assertTrue(issued["permit"]["permit_no"].startswith("XK-20261205-"))
        self.assertEqual(issued["order"]["status"], "许可已签发")

    # ---------------- 断线重试与原申请查询 ----------------

    def test_09_signout_retry_returns_original_application(self) -> None:
        body = {
            "client_request_id": "CAP-RETRY-TEST-001",
            "captain": "王建国",
            "note": "首次提交响应丢失，终端重试",
        }
        first = self.client.post(
            "/api/nav_review/orders/XH-20261205-005/signout-requests", json=body
        ).json()
        self.assertTrue(first["ok"])
        req_no = first["request"]["request_no"]
        self.assertFalse(first["replayed"])

        second = self.client.post(
            "/api/nav_review/orders/XH-20261205-005/signout-requests", json=body
        ).json()
        self.assertTrue(second["ok"])
        self.assertTrue(second["replayed"])
        self.assertEqual(second["request"]["request_no"], req_no)
        self.assertEqual(second["request"]["attempts"], 2)

        by_client = self.client.get(
            "/api/nav_review/signout-requests/lookup",
            params={"key": "CAP-RETRY-TEST-001"},
        ).json()
        self.assertTrue(by_client["ok"])
        self.assertEqual(by_client["request"]["request_no"], req_no)

        by_no = self.client.get(f"/api/nav_review/signout-requests/{req_no}").json()
        self.assertTrue(by_no["ok"])
        self.assertEqual(by_no["review_no"], "XH-20261205-005")

        missing = self.client.get(
            "/api/nav_review/signout-requests/lookup", params={"key": "NO-SUCH-KEY"}
        ).json()
        self.assertFalse(missing["ok"])

    # ---------------- 离线出航回报幂等 ----------------

    def test_10_offline_departure_report_idempotent(self) -> None:
        body = {
            "report_type": "departed",
            "actual_departure_at": "2026-12-05 20:32",
            "client_request_id": "DEP-OFFLINE-001",
            "channel": "船载终端（离线补报）",
            "captain": "王建国",
        }
        first = self.client.post(
            "/api/nav_review/orders/XH-20261205-005/departure-report", json=body
        ).json()
        self.assertTrue(first["ok"], first["message"])
        self.assertEqual(first["order"]["status"], "已出航")
        self.assertTrue(first["order"]["departure_confirmed"])
        self.assertEqual(first["order"]["actual_departure_at"], "2026-12-05 20:32")
        permit = first["order"]["permits"][-1]
        self.assertEqual(permit["status"], "在途")

        second = self.client.post(
            "/api/nav_review/orders/XH-20261205-005/departure-report", json=body
        ).json()
        self.assertTrue(second["ok"])
        self.assertTrue(second["replayed"])
        self.assertEqual(len(first["order"]["departure_reports"]), 1)
        # 重试没有产生第二条回报
        detail = self.client.get("/api/nav_review/orders/XH-20261205-005").json()["order"]
        self.assertEqual(len(detail["departure_reports"]), 1)

    # ---------------- 新建单全链路（显式时间，确定性） ----------------

    def test_11_create_order_observation_flow_and_post_departure_high(self) -> None:
        created = self.client.post("/api/nav_review/orders", json={
            "segment_no": "SEG-TEST-FLOW-01",
            "segment_name": "测试航段",
            "monitor_area": "测试监测区",
            "船名": "测试船",
            "船号": "MINYU-TEST-1",
            "船长": "测试船长",
            "planned_departure_at": "2026-12-10 09:00",
            "wave_limit_m": 2.0,
            "duty_dispatcher": "周海峰",
        }).json()
        self.assertTrue(created["ok"], created.get("message"))
        review_no = created["order"]["review_no"]

        # 登记出航前低浪（待确认）
        obs = self.client.post("/api/nav_review/observations", json={
            "segment_no": "SEG-TEST-FLOW-01",
            "monitor_area": "测试监测区",
            "sampled_at": "2026-12-10 08:30",
            "recorded_at": "2026-12-10 08:35",
            "wave_height_m": 1.0,
            "wind_level": "3级",
            "recorder": "测试员",
            "status": "待确认",
        }).json()
        self.assertTrue(obs["ok"], obs.get("message"))
        obs_id = obs["observation"]["obs_id"]

        # 未确认时不能签发
        issue_before = self.client.post(
            f"/api/nav_review/orders/{review_no}/permits", json={}
        ).json()
        self.assertFalse(issue_before["ok"])
        self.assertIn("已确认", issue_before["message"])

        # 确认后复核通过 → 签发许可 → 签出受理
        self.assertTrue(self.client.post(
            f"/api/nav_review/observations/{obs_id}/confirm",
            json={"at": "2026-12-10 08:40"},
        ).json()["ok"])
        issue = self.client.post(
            f"/api/nav_review/orders/{review_no}/permits",
            json={"at": "2026-12-10 08:45", "actor": "周海峰"},
        ).json()
        self.assertTrue(issue["ok"], issue["message"])
        permit_no = issue["permit"]["permit_no"]

        so = self.client.post(
            f"/api/nav_review/orders/{review_no}/signout-requests",
            json={"client_request_id": "TEST-SO-1", "requested_at": "2026-12-10 08:50"},
        ).json()
        self.assertTrue(so["ok"])
        accept = self.client.post(
            f"/api/nav_review/orders/{review_no}/signout-requests/{so['request']['request_no']}/accept",
            json={"at": "2026-12-10 08:55"},
        ).json()
        self.assertTrue(accept["ok"], accept["message"])

        # 船长离线回报实际出航 09:05
        dep = self.client.post(
            f"/api/nav_review/orders/{review_no}/departure-report",
            json={"report_type": "departed", "actual_departure_at": "2026-12-10 09:05",
                  "client_request_id": "TEST-DEP-1"},
        ).json()
        self.assertTrue(dep["ok"], dep["message"])
        self.assertEqual(dep["order"]["status"], "已出航")

        # 出航后补录 3.0m 高浪（直接以已确认登记）→ 转返航核实，不得回到待出航
        late = self.client.post("/api/nav_review/observations", json={
            "segment_no": "SEG-TEST-FLOW-01",
            "monitor_area": "测试监测区",
            "sampled_at": "2026-12-10 10:00",
            "recorded_at": "2026-12-10 10:10",
            "wave_height_m": 3.0,
            "wind_level": "8级",
            "recorder": "测试员",
            "status": "已确认",
            "at": "2026-12-10 10:10",
        }).json()
        self.assertTrue(late["ok"], late.get("message"))
        detail = self.client.get(f"/api/nav_review/orders/{review_no}").json()["order"]
        self.assertEqual(detail["status"], "返航核实中")
        self.assertTrue(detail["departure_confirmed"])
        self.assertNotIn(detail["status"], ("待复核", "待出航", "签出待受理"))
        todo_types = [t["type"] for t in detail["todos"]]
        self.assertIn("出航后高浪·返航核实", todo_types)

        # 数据校验：非法时间/浪高
        bad = self.client.post("/api/nav_review/orders", json={
            "segment_no": "X", "planned_departure_at": "not-a-time", "船名": "X",
        }).json()
        self.assertFalse(bad["ok"])
        bad_obs = self.client.post("/api/nav_review/observations", json={
            "segment_no": "SEG-TEST-FLOW-01", "sampled_at": "2026-12-10 11:00",
        }).json()
        self.assertFalse(bad_obs["ok"])

    # ---------------- 通用资源路由适配与待办 ----------------

    def test_12_generic_resource_actions(self) -> None:
        resp = self.client.post("/api/nav_review/1/actions", json={"action": "重新复核"})
        data = resp.json()
        self.assertTrue(data["ok"], data["message"])
        self.assertIn("XH-20261205-001", data["entry"]["review_no"])

        unknown = self.client.post("/api/nav_review/1/actions", json={"action": "不存在的动作"})
        self.assertFalse(unknown.json()["ok"])

        created = self.client.post("/api/nav_review", json={"values": {
            "segment_no": "SEG-GENERIC-1",
            "planned_departure_at": "2026-12-12 08:00",
            "船名": "通用测试船",
            "船号": "MINYU-G-1",
            "船长": "通用船长",
            "monitor_area": "通用监测区",
        }}).json()
        self.assertTrue(created["ok"], created.get("message"))
        self.assertIsNotNone(created["entry"]["review_no"])

    def test_13_todo_complete(self) -> None:
        resp = self.client.post("/api/nav_review/todos/DB-20261205-001/complete",
                               json={"result": "已电话核实补录并受理"})
        self.assertTrue(resp.json()["ok"])
        todos = self.client.get("/api/nav_review/todos").json()["items"]
        todo = next(t for t in todos if t["todo_no"] == "DB-20261205-001")
        self.assertEqual(todo["status"], "已完成")
        self.assertIn("电话核实", todo["complete_result"])

    def test_14_unknown_order_404(self) -> None:
        resp = self.client.get("/api/nav_review/orders/XH-NOPE")
        self.assertEqual(resp.status_code, 404)
        resp = self.client.post("/api/nav_review/orders/XH-NOPE/evaluate", json={})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["ok"])


if __name__ == "__main__":
    unittest.main()
