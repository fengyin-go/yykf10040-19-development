"""工序验收领域服务：验收确认前检查前置工序（材料/砼/钢筋），整改联动回写。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def mark_closure_confirmed(
    entry: dict[str, Any],
    *,
    section: str,
    round_no: int,
    evidence_no: str,
    source: dict[str, Any],
    writeoff_id: int,
    operator: str | None,
    remark: str | None,
) -> dict[str, Any]:
    """凭闭水证据号办理工序验收确认。

    关键点：把「当时实际采用的那一条闭水试验」整体快照进验收单，
    此后补记、更正或调整结果排序都只影响闭水记录链，不回写这份历史来源。
    """
    used_id = source.get("id")
    entry["status"] = "已确认"
    entry["pending"] = False
    entry["abnormal"] = False
    entry["区段"] = section
    entry["闭水轮次"] = round_no
    entry["闭水证据号"] = evidence_no
    entry["验收结果"] = (
        f"闭水核销：{source.get('结论', '')}"
        f"（证据号 {evidence_no}，采用闭水记录 #{used_id} "
        f"v{source.get('版本', 1)}）"
    )
    if operator:
        entry["验收人员"] = operator
    entry["闭水核销"] = {
        "核销键": f"{section}|{round_no}",
        "核销记录id": writeoff_id,
        "证据号": evidence_no,
        "采用闭水记录id": used_id,
        "采用版本": source.get("版本", 1),
        "采用结论": source.get("结论"),
        "来源快照": dict(source),
        "办理人": operator or "监理",
        "备注": remark or "",
        "办理时间": datetime.now().isoformat(timespec="seconds"),
    }
    return entry


class InspectionService(BaseModuleService):
    MODULE = "inspection"
    ENTITY = "工序验收"
    OPERATION_TERM = "确认验收"
    # 末尾追加闭水核销联动字段：通用登记/列表会原样保留，供凭证据号验收回写。
    LIST_FIELDS = [
        "工序名称", "验收日期", "验收结果", "验收人员", "登记编号", "负责人", "附注",
        "区段", "闭水轮次", "闭水证据号",
    ]
    REQUIRED_FIELDS = ["工序名称", "验收日期", "验收结果"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认验收": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _check_preconditions(self, entry: dict[str, Any]) -> tuple[bool, str]:
        """确认验收前检查：该施工部位的材料是否已进场确认、砼浇筑是否完成。"""
        site = entry.get("施工部位") or entry.get("验收部位") or entry.get("工序名称", "")
        issues = []
        # 材料进场检查
        in_rows = store.rows("material_in")
        if not any(
            r.get("status") == "已确认"
            for r in in_rows
        ):
            issues.append("暂无已确认进场材料")
        # 砼浇筑检查
        concrete_rows = store.rows("concrete")
        concrete_done = any(
            r.get("status") == "已确认" and site in str(r.get("浇筑部位", ""))
            for r in concrete_rows
        )
        if not concrete_done:
            issues.append("该部位砼浇筑未确认")
        # 钢筋验收检查
        rebar_rows = store.rows("rebar")
        rebar_done = any(
            r.get("status") == "已确认"
            for r in rebar_rows
        )
        if issues:
            return False, "；".join(issues)
        return True, "前置检查通过"

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if target == "已确认":
            ok, msg = self._check_preconditions(entry)
            if not ok:
                return None, f"前置条件不满足：{msg}"
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 闭水证据核销是跨模块编排（闭水证据链 + 核销台账 + 工序验收 + 止水待办），
        # 由 WaterStopService 在自己的多模块写事务里提交；不能套基类的 inspection
        # 单模块事务，否则两个写事务会在 SQLite 写锁上互相等待。
        if action in ("确认闭水验收", "凭闭水证据核销"):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            return self._run_closure_acceptance(entry)
        return super().run_action(entry_id, action)

    def _run_closure_acceptance(
        self, entry: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """通用工序验收动作入口：凭验收单上登记的区段/轮次/证据号办理闭水核销。"""
        from app.services import service_for
        from app.services.water_stop import ClosureBusinessError

        water_stop = service_for("water_stop")
        closure_id = entry.get("闭水记录id")
        try:
            result = water_stop.accept_closure(
                section=entry.get("区段"),
                round=entry.get("闭水轮次"),
                evidence_no=entry.get("闭水证据号"),
                closure_id=closure_id if isinstance(closure_id, int) else None,
                application_id=entry.get("id"),
                operator=entry.get("验收人员") or "监理",
            )
        except ClosureBusinessError as exc:
            return None, str(exc)
        return result.get("inspection") or entry, result["message"]
