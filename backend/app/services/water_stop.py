"""止水节点领域服务。

除通用节点台账（基类骨架）外，本模块承载「闭水证据」子域：

- 闭水记录按 **实际区段（如 S4，精确匹配，S4≠S40）+ 闭水轮次（第 N 轮）+ 证据号（如 T22）**
  组成证据链；同名证据号可以在不同区段各存一条，互不串用。
- 施工员更正结果时追加新版本，旧版本标记「已失效」并指向接续版本；同区同轮且仍合格的
  更正就是原选中窗口可继续使用的「接续结果」。
- 监理凭闭水证据号办理工序验收：服务沿证据链解析当前有效版本，把当时采用的试验整体快照
  到验收单与核销台账（历史来源不可变），同一「区段+轮次」只核销一次，结果同步止水待办。
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime
import re
from typing import Any

from app.services.base import BaseModuleService
from app.services.inspection import mark_closure_confirmed
from app.store import store

CLOSURE_MODULE = "water_closure"
WRITEOFF_MODULE = "closure_writeoff"

_CN_ROUND = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_CONCLUSION_ALIASES = {
    "合格": "合格", "符合要求": "合格", "pass": "合格", "passed": "合格", "ok": "合格",
    "不合格": "不合格", "不符合要求": "不合格", "fail": "不合格", "failed": "不合格",
}


class ClosureBusinessError(Exception):
    """可预期的业务拒绝；路由统一转成 {ok: false, message, code}，不抛 500。"""

    def __init__(self, message: str, code: str = "REJECTED", extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.extra = extra or {}


def normalize_section(value: Any) -> str:
    """区段编码规范化：去空白、大写。S4 与 S40 规范化后仍不相等。"""
    return re.sub(r"\s+", "", str(value or "")).strip().upper()


def normalize_round(value: Any) -> int | None:
    """轮次规范化：接受 2 / '2' / '第二轮' / '第2轮' / '二'。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        return None
    match = re.search(r"\d+", text)
    if match:
        return int(match.group())
    for char, number in _CN_ROUND.items():
        if char in text:
            return number
    return None


def round_label(round_no: int) -> str:
    return f"第{int(round_no)}轮"


def normalize_conclusion(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if not text:
        return None
    if "不合格" in text or "不符合" in text or "fail" in text:
        return "不合格"
    if "合格" in text or "符合" in text or "pass" in text or text == "ok":
        return "合格"
    return _CONCLUSION_ALIASES.get(text)


def chain_key(section: str, round_no: int, evidence_no: str) -> str:
    return f"{section}|{int(round_no)}|{str(evidence_no).strip()}"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def effective_head(chain_rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """证据链的当前有效版本：优先状态=有效且版本最大者；兜底取版本最大记录。"""
    if not chain_rows:
        return None
    ordered = sorted(chain_rows, key=lambda r: (int(r.get("版本", 1) or 1), int(r.get("id", 0))))
    active = [r for r in ordered if r.get("状态") == "有效"]
    return active[-1] if active else ordered[-1]


def compact_record(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "区段": row.get("区段"),
        "轮次": row.get("轮次"),
        "轮次名称": row.get("轮次名称"),
        "证据号": row.get("证据号"),
        "结论": row.get("结论"),
        "记录类型": row.get("记录类型"),
        "版本": row.get("版本"),
        "状态": row.get("状态"),
        "检测日期": row.get("检测日期"),
        "登记人": row.get("登记人"),
        "闭水结果": row.get("闭水结果"),
        "备注": row.get("备注"),
        "更正自": row.get("更正自"),
        "接续": row.get("接续"),
        "created_at": row.get("created_at"),
    }


class WaterStopService(BaseModuleService):
    MODULE = "water_stop"
    ENTITY = "止水节点"
    OPERATION_TERM = "确认止水"
    ACTION_HOLD = None
    LIST_FIELDS = ["节点部位", "止水材料", "施工日期", "闭水结果", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["节点部位", "止水材料", "施工日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认止水": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------
    # 查询：按实际区段 + 轮次精确查找可核销闭水记录
    # ------------------------------------------------------------------
    def _build_chains(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            key = row.get("链键") or chain_key(
                str(row.get("区段", "")), int(row.get("轮次", 0) or 0), str(row.get("证据号", ""))
            )
            groups.setdefault(key, []).append(row)
        chains = []
        for key, chain_rows in groups.items():
            chain_rows.sort(key=lambda r: (int(r.get("版本", 1) or 1), int(r.get("id", 0))))
            first = chain_rows[0]
            round_no = int(first.get("轮次", 0) or 0)
            chains.append(
                {
                    "key": key,
                    "区段": first.get("区段"),
                    "轮次": round_no,
                    "轮次名称": first.get("轮次名称") or round_label(round_no),
                    "证据号": first.get("证据号"),
                    "rows": chain_rows,
                    "head": effective_head(chain_rows),
                }
            )
        return chains

    def search_closures(
        self,
        *,
        section: str | None = None,
        round: str | int | None = None,
        evidence: str | None = None,
        include_invalid: bool = False,
    ) -> dict[str, Any]:
        section_text = str(section or "").strip()
        round_text = str(round or "").strip()
        section_norm = normalize_section(section_text) if section_text else None
        round_norm = normalize_round(round) if round_text else None
        if round_text and round_norm is None:
            raise ClosureBusinessError(
                f"闭水轮次「{round}」无法识别，请填写数字（2）或中文轮次（第二轮）。",
                code="BAD_ROUND",
            )
        evidence_norm = str(evidence or "").strip() or None

        chains = self._build_chains(store.rows(CLOSURE_MODULE))
        ledger = store.rows(WRITEOFF_MODULE)
        inspections = store.rows("inspection")

        items: list[dict[str, Any]] = []
        for chain in chains:
            # 精确匹配实际区段与本轮：S4 的查询永远不会带出 S40。
            if section_norm is not None and chain["区段"] != section_norm:
                continue
            if round_norm is not None and chain["轮次"] != round_norm:
                continue
            if evidence_norm is not None and str(chain["证据号"]).casefold() != evidence_norm.casefold():
                continue
            head = chain["head"]
            if not include_invalid and head.get("状态") != "有效":
                continue
            writeoff = next(
                (w for w in ledger if w.get("核销键") == f'{chain["区段"]}|{chain["轮次"]}'),
                None,
            )
            acceptance = None
            if writeoff:
                insp = next(
                    (i for i in inspections if int(i.get("id", -1)) == int(writeoff.get("inspection_id", -1))),
                    None,
                )
                if insp is not None:
                    acceptance = {
                        "id": insp.get("id"),
                        "登记编号": insp.get("登记编号"),
                        "status": insp.get("status"),
                        "验收结果": insp.get("验收结果"),
                    }
            dto = compact_record(head)
            dto.update(
                {
                    "chain_key": chain["key"],
                    "可核销": head.get("结论") == "合格",
                    "版本链": [compact_record(r) for r in chain["rows"]],
                    "核销": (
                        {
                            "id": writeoff.get("id"),
                            "核销键": writeoff.get("核销键"),
                            "状态": writeoff.get("状态"),
                            "inspection_id": writeoff.get("inspection_id"),
                            "closure_id": writeoff.get("closure_id"),
                            "operator": writeoff.get("operator"),
                            "created_at": writeoff.get("created_at"),
                        }
                        if writeoff
                        else None
                    ),
                    "验收单": acceptance,
                }
            )
            items.append(dto)

        items.sort(key=lambda d: (str(d.get("区段")), int(d.get("轮次", 0)), str(d.get("created_at") or ""), int(d.get("id", 0))))
        return {
            "ok": True,
            "items": items,
            "total": len(items),
            "query": {"section": section_norm, "round": round_norm, "evidence": evidence_norm},
        }

    def list_writeoffs(self) -> dict[str, Any]:
        ledger = sorted(store.rows(WRITEOFF_MODULE), key=lambda w: int(w.get("id", 0)))
        inspections = store.rows("inspection")
        items = []
        for wo in ledger:
            insp = next((i for i in inspections if int(i.get("id", -1)) == int(wo.get("inspection_id", -1))), None)
            items.append(
                {
                    **{k: v for k, v in wo.items() if k != "source_snapshot"},
                    "来源快照": wo.get("source_snapshot"),
                    "验收单状态": insp.get("status") if insp else None,
                    "验收单编号": insp.get("登记编号") if insp else None,
                }
            )
        return {"ok": True, "items": items, "total": len(items)}

    # ------------------------------------------------------------------
    # 登记 / 更正 / 补测
    # ------------------------------------------------------------------
    def _next_id(self, rows: list[dict[str, Any]]) -> int:
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    def _build_record(
        self,
        *,
        record_id: int,
        section: str,
        round_no: int,
        evidence_no: str,
        conclusion: str,
        values: dict[str, Any],
        record_type: str,
        version: int,
        status: str,
        operator: str | None,
        now: str,
        corrected_from: int | None = None,
        retest_ref: int | None = None,
    ) -> dict[str, Any]:
        return {
            "id": record_id,
            # 闭水记录自身的版本生命周期：有效（当前版本）/ 已失效（被更正取代）。
            "状态": status,
            "区段": section,
            "轮次": round_no,
            "轮次名称": round_label(round_no),
            "证据号": evidence_no,
            "结论": conclusion,
            "闭水结果": str(values.get("闭水结果") or values.get("结果说明") or "").strip(),
            "记录类型": record_type,
            "版本": version,
            "链键": chain_key(section, round_no, evidence_no),
            "更正自": corrected_from,
            "补测参照": retest_ref,
            "接续": None,
            "检测日期": str(values.get("检测日期") or date.today().isoformat()).strip(),
            "登记人": str(operator or values.get("登记人") or "施工员").strip(),
            "备注": str(values.get("备注") or values.get("remark") or "").strip(),
            "created_at": now,
        }

    def _upsert_todo(
        self,
        todos: list[dict[str, Any]],
        *,
        section: str,
        round_no: int,
        evidence_no: str,
        record: dict[str, Any],
        phase: str,
        writeoff: dict[str, Any] | None = None,
        inspection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """把闭水轮次的最新状态同步到止水节点待办（water_stop 台账）。"""
        todo_key = f"{section}|{round_no}"
        todo = next((t for t in todos if t.get("核销键") == todo_key), None)
        now = now_iso()
        if todo is None:
            todo = {
                "id": self._next_id(todos),
                "status": "待确认",
                "pending": True,
                "abnormal": False,
            }
            todos.append(todo)
        todo["节点部位"] = f"{section}区{round_label(round_no)}闭水节点"
        todo["止水材料"] = "闭水试验"
        todo["施工日期"] = record.get("检测日期") or date.today().isoformat()
        todo["闭水结果"] = record.get("结论")
        todo["登记编号"] = evidence_no
        todo["负责人"] = record.get("登记人") or todo.get("负责人") or "施工员"
        todo["核销键"] = todo_key
        todo["区段"] = section
        todo["闭水轮次"] = round_no
        todo["闭水证据号"] = evidence_no
        todo["闭水记录id"] = record.get("id")
        todo["同步时间"] = now

        if phase == "accepted" and writeoff is not None and inspection is not None:
            todo["status"] = "已确认"
            todo["pending"] = False
            todo["abnormal"] = False
            todo["闭水核销id"] = writeoff.get("id")
            todo["工序验收id"] = inspection.get("id")
            todo["附注"] = (
                f"闭水已核销并同步工序验收：证据号 {evidence_no} 采用记录 #{record.get('id')} "
                f"v{record.get('版本', 1)}（{record.get('结论')}）；验收单 "
                f"{inspection.get('登记编号') or inspection.get('id')} 已确认；核销台账 #{writeoff.get('id')}。"
            )
        elif phase == "corrected":
            todo["status"] = "待确认"
            todo["pending"] = True
            todo["附注"] = (
                f"闭水证据号 {evidence_no} 已更正为接续记录 #{record.get('id')} "
                f"v{record.get('版本', 1)}（{record.get('结论')}），原记录已失效；"
                f"监理可在原选中窗口凭号办理验收。{record.get('备注') or ''}".strip()
            )
        else:
            todo["status"] = "待确认"
            todo["pending"] = True
            todo["附注"] = (
                f"闭水证据号 {evidence_no}（{record.get('记录类型', '初测')} "
                f"#{record.get('id')} v{record.get('版本', 1)}，{record.get('结论')}）"
                f"已登记，等待监理按区段+轮次查找并凭证据号办理工序验收。{record.get('备注') or ''}"
            ).strip()
        return todo

    def register_closure(self, values: dict[str, Any], *, remark: str | None = None, operator: str | None = None) -> dict[str, Any]:
        values = dict(values or {})
        if remark and not values.get("备注"):
            values["备注"] = remark
        section = normalize_section(values.get("区段"))
        round_no = normalize_round(values.get("轮次"))
        evidence_no = str(values.get("证据号") or "").strip()
        conclusion = normalize_conclusion(values.get("结论"))
        missing = [
            label
            for label, ok in [
                ("区段", bool(section)),
                ("闭水轮次", round_no is not None),
                ("闭水证据号", bool(evidence_no)),
                ("闭水结论", conclusion is not None),
            ]
            if not ok
        ]
        if missing:
            raise ClosureBusinessError(f"登记闭水记录缺少必填字段：{'、'.join(missing)}", code="MISSING_FIELDS")
        record_type = str(values.get("记录类型") or "初测").strip()
        if record_type not in {"初测", "补测", "更正"}:
            record_type = "初测"

        with store.edit_many(CLOSURE_MODULE, self.MODULE) as buckets:
            rows = buckets[CLOSURE_MODULE]
            todos = buckets[self.MODULE]
            key = chain_key(section, round_no, evidence_no)
            chain_rows = [r for r in rows if r.get("链键") == key]
            if record_type == "初测" and effective_head(chain_rows) is not None:
                head = effective_head(chain_rows)
                raise ClosureBusinessError(
                    f"{section} {round_label(round_no)} 证据号 {evidence_no} 已有有效记录 "
                    f"#{head.get('id')}（v{head.get('版本', 1)}）；结果有变请提交「更正」，不要重复登记。",
                    code="DUPLICATE_CHAIN",
                    extra={"existing_id": head.get("id")},
                )
            record_id = self._next_id(rows)
            record = self._build_record(
                record_id=record_id,
                section=section,
                round_no=round_no,
                evidence_no=evidence_no,
                conclusion=conclusion,  # type: ignore[arg-type]
                values=values,
                record_type=record_type,
                version=1,
                status="有效",
                operator=operator,
                now=now_iso(),
                retest_ref=values.get("补测参照id"),
            )
            rows.append(record)
            todo = self._upsert_todo(
                todos, section=section, round_no=round_no, evidence_no=evidence_no,
                record=record, phase="registered",
            )
        return {
            "ok": True,
            "message": f"闭水记录已登记：{section} {round_label(round_no)} 证据号 {evidence_no}，结论「{conclusion}」。",
            "record": record,
            "todo": todo,
        }

    def correct_closure(
        self,
        closure_id: int,
        values: dict[str, Any],
        *,
        operator: str | None = None,
        remark: str | None = None,
    ) -> dict[str, Any]:
        values = dict(values or {})
        if remark and not values.get("备注"):
            values["备注"] = remark
        with store.edit_many(CLOSURE_MODULE, self.MODULE) as buckets:
            rows = buckets[CLOSURE_MODULE]
            todos = buckets[self.MODULE]
            source = next((r for r in rows if int(r.get("id", -1)) == int(closure_id)), None)
            if source is None:
                raise ClosureBusinessError(f"闭水记录 #{closure_id} 不存在。", code="NOT_FOUND")
            if source.get("状态") != "有效":
                raise ClosureBusinessError(
                    f"闭水记录 #{closure_id} 已被接续版本 #{source.get('接续')} 取代并失效，"
                    "请对当前有效版本提交更正。",
                    code="SUPERSEDED",
                )
            section = str(source.get("区段"))
            round_no = int(source.get("轮次", 0))
            evidence_no = str(source.get("证据号"))
            # 更正必须同区同轮：载荷即使带了不同区段/轮次也直接拒绝。
            if values.get("区段") and normalize_section(values.get("区段")) != normalize_section(section):
                raise ClosureBusinessError("更正只能针对原记录的实际区段，不能跨区段更正。", code="SECTION_MISMATCH")
            if values.get("轮次") and normalize_round(values.get("轮次")) != round_no:
                raise ClosureBusinessError("更正只能针对原记录的同一闭水轮次，不能跨轮次更正。", code="ROUND_MISMATCH")
            conclusion = normalize_conclusion(values.get("结论") or source.get("结论"))
            if conclusion is None:
                raise ClosureBusinessError("更正结果的闭水结论必须为「合格」或「不合格」。", code="BAD_CONCLUSION")

            new_id = self._next_id(rows)
            new_record = self._build_record(
                record_id=new_id,
                section=section,
                round_no=round_no,
                evidence_no=evidence_no,
                conclusion=conclusion,
                values=values,
                record_type="更正",
                version=int(source.get("版本", 1) or 1) + 1,
                status="有效",
                operator=operator,
                now=now_iso(),
                corrected_from=closure_id,
            )
            rows.append(new_record)
            source["状态"] = "已失效"
            source["接续"] = new_id
            todo = self._upsert_todo(
                todos, section=section, round_no=round_no, evidence_no=evidence_no,
                record=new_record, phase="corrected",
            )
        return {
            "ok": True,
            "message": (
                f"已提交更正：{section} {round_label(round_no)} 证据号 {evidence_no} 的接续记录 "
                f"#{new_id}（v{new_record['版本']}，结论「{conclusion}」）；原记录 #{closure_id} 已标记失效，"
                "原选中窗口提交验收时将解析到这条同区同轮的有效接续结果。"
            ),
            "record": new_record,
            "previous": compact_record(source),
            "todo": todo,
        }

    def register_retest(
        self,
        closure_id: int,
        values: dict[str, Any],
        *,
        operator: str | None = None,
        remark: str | None = None,
    ) -> dict[str, Any]:
        """施工员对某轮闭水组织补测：补测通常生成新证据号的合格/不合格记录。"""
        values = dict(values or {})
        with store.edit_many(CLOSURE_MODULE) as buckets:
            rows = buckets[CLOSURE_MODULE]
            ref = next((r for r in rows if int(r.get("id", -1)) == int(closure_id)), None)
            if ref is None:
                raise ClosureBusinessError(f"参照闭水记录 #{closure_id} 不存在。", code="NOT_FOUND")
        values.setdefault("区段", ref.get("区段"))
        values.setdefault("轮次", ref.get("轮次"))
        values.setdefault("记录类型", "补测")
        values["记录类型"] = "补测"
        values["补测参照id"] = closure_id
        result = self.register_closure(values, remark=remark, operator=operator)
        result["message"] = (
            f"已登记 {ref.get('区段')} {round_label(int(ref.get('轮次', 0)))} 补测记录 "
            f"#{result['record']['id']}（证据号 {result['record']['证据号']}，"
            f"结论「{result['record']['结论']}」）；监理可凭新证据号重新办理验收确认。"
        )
        return result

    # ------------------------------------------------------------------
    # 凭闭水证据号办理工序验收（核心核销编排）
    # ------------------------------------------------------------------
    def _new_inspection(
        self, inspections: list[dict[str, Any]], section: str, round_no: int,
        evidence_no: str, operator: str | None,
    ) -> dict[str, Any]:
        inspection_id = self._next_id(inspections)
        today = date.today().isoformat()
        return {
            "id": inspection_id,
            "status": "待确认",
            "pending": True,
            "abnormal": False,
            "工序名称": f"{section}区{round_label(round_no)}闭水工序验收",
            "验收日期": today,
            "验收结果": "凭闭水证据号核销中",
            "验收人员": operator or "监理",
            "登记编号": f"INSP-CL-{section}-R{round_no}-{inspection_id}",
            "负责人": operator or "监理",
            "附注": f"凭闭水证据号 {evidence_no} 办理闭水核销",
            "区段": section,
            "闭水轮次": round_no,
            "闭水证据号": evidence_no,
        }

    def accept_closure(
        self,
        *,
        section: Any,
        round: Any,
        evidence_no: str | None = None,
        closure_id: int | None = None,
        application_id: int | None = None,
        operator: str | None = "监理",
        remark: str | None = None,
    ) -> dict[str, Any]:
        sec = normalize_section(section)
        round_no = normalize_round(round)
        if not sec:
            raise ClosureBusinessError("办理验收必须提供实际区段（如 S4）。", code="BAD_REQUEST")
        if round_no is None:
            raise ClosureBusinessError("办理验收必须提供闭水轮次（如 2 或 第二轮）。", code="BAD_REQUEST")
        evidence_text = str(evidence_no or "").strip() or None

        with store.edit_many(
            CLOSURE_MODULE, WRITEOFF_MODULE, "inspection", self.MODULE
        ) as buckets:
            closures = buckets[CLOSURE_MODULE]
            ledger = buckets[WRITEOFF_MODULE]
            inspections = buckets["inspection"]
            todos = buckets[self.MODULE]
            round_key = f"{sec}|{round_no}"

            # 幂等：同一区段同一轮次只核销一次；重复提交直接回放首次核销结果。
            existing = next((w for w in ledger if w.get("核销键") == round_key), None)
            if existing is not None:
                insp = next(
                    (i for i in inspections if int(i.get("id", -1)) == int(existing.get("inspection_id", -1))),
                    None,
                )
                todo = next((t for t in todos if t.get("核销键") == round_key), None)
                snapshot = existing.get("source_snapshot") or {}
                return {
                    "ok": True,
                    "duplicate": True,
                    "code": "ALREADY_WRITTEN_OFF",
                    "message": (
                        f"{sec} {round_label(round_no)} 闭水已于 {existing.get('created_at')} "
                        f"凭证据号 {existing.get('证据号')} 核销（验收单 #{existing.get('inspection_id')}，"
                        f"当时采用记录 #{existing.get('closure_id')} v{snapshot.get('版本', 1)}）。"
                        "同一轮次重复提交只记一次核销，本次不再重复办理。"
                    ),
                    "writeoff": existing,
                    "inspection": insp,
                    "source": snapshot,
                    "todo": todo,
                }

            # 解析原选中窗口指向的记录 / 证据链。
            selected = None
            if closure_id is not None:
                selected = next((r for r in closures if int(r.get("id", -1)) == int(closure_id)), None)
                if selected is None:
                    raise ClosureBusinessError(f"原选中的闭水记录 #{closure_id} 不存在。", code="NOT_FOUND")
                actual_section = normalize_section(selected.get("区段"))
                actual_round = normalize_round(selected.get("轮次"))
                if actual_section != sec or actual_round != round_no:
                    raise ClosureBusinessError(
                        f"验收坐标 {sec}/{round_label(round_no)} 与所选记录 #{closure_id} 的实际区段 "
                        f"{selected.get('区段')}、{round_label(actual_round or 0)} 不符；"
                        "查询和验收只接受实际区段与本轮相符的闭水记录。",
                        code="SECTION_ROUND_MISMATCH",
                    )
                chain_key_value = selected.get("链键")
                chain_evidence = str(selected.get("证据号"))
                if evidence_text and evidence_text.casefold() != chain_evidence.casefold():
                    raise ClosureBusinessError(
                        f"提交的证据号 {evidence_text} 与原选中记录的证据号 {chain_evidence} 不一致。",
                        code="EVIDENCE_MISMATCH",
                    )
                evidence_text = chain_evidence
            else:
                if not evidence_text:
                    raise ClosureBusinessError(
                        "工序验收凭闭水证据号办理，请提供证据号或原选中的闭水记录 id。",
                        code="EVIDENCE_REQUIRED",
                    )
                chain_key_value = chain_key(sec, round_no, evidence_text)

            chain = [r for r in closures if r.get("链键") == chain_key_value]
            if not chain:
                raise ClosureBusinessError(
                    f"未找到 {sec} {round_label(round_no)} 证据号 {evidence_text} 的闭水记录；"
                    "查询和验收只接受实际区段与本轮相符的记录，S4 与 S40 的同名报告不可混同。",
                    code="CLOSURE_NOT_FOUND",
                )

            head = effective_head(chain)
            if normalize_section(head.get("区段")) != sec or normalize_round(head.get("轮次")) != round_no:
                raise ClosureBusinessError(
                    "证据链当前有效记录的实际区段/轮次与验收坐标不符，已拒绝办理。",
                    code="SECTION_ROUND_MISMATCH",
                )

            if head.get("结论") != "合格":
                qualified_round = [
                    compact_record(r)
                    for r in closures
                    if normalize_section(r.get("区段")) == sec
                    and normalize_round(r.get("轮次")) == round_no
                    and r.get("状态") == "有效"
                    and r.get("结论") == "合格"
                ]
                raise ClosureBusinessError(
                    f"证据号 {evidence_text} 的当前有效结果为「{head.get('结论')}」"
                    f"（{head.get('记录类型')} #{head.get('id')} v{head.get('版本', 1)}），"
                    "不能把该结果作为合格依据核销；请施工员据此决定是否补测，"
                    "补测合格后凭新的闭水证据号再让监理确认一次。",
                    code="NEED_RETEST",
                    extra={"head": compact_record(head), "qualified_records": qualified_round},
                )

            # 现有工序验收申请（原选中窗口建单）优先；没有则现场补建一张验收单。
            if application_id is not None:
                inspection = next(
                    (i for i in inspections if int(i.get("id", -1)) == int(application_id)), None
                )
                if inspection is None:
                    raise ClosureBusinessError(
                        f"工序验收申请 #{application_id} 不存在，无法凭现有申请办理确认。",
                        code="APPLICATION_NOT_FOUND",
                    )
            else:
                inspection = self._new_inspection(inspections, sec, round_no, evidence_text or "", operator)
                inspections.append(inspection)

            # 冻结当时采用的试验：后续更正/补记/排序都不会改动这份快照。
            source_snapshot = deepcopy(head)
            writeoff_id = self._next_id(ledger)
            created_at = now_iso()
            writeoff = {
                "id": writeoff_id,
                "核销键": round_key,
                "区段": sec,
                "轮次": round_no,
                "轮次名称": round_label(round_no),
                "证据号": evidence_text,
                "状态": "已核销",
                "inspection_id": inspection["id"],
                "application_id": inspection["id"],
                "closure_id": head["id"],
                "chain_key": chain_key_value,
                "chain_ids": [
                    r["id"]
                    for r in sorted(chain, key=lambda r: (int(r.get("版本", 1) or 1), int(r["id"])))
                ],
                "source_snapshot": source_snapshot,
                "operator": operator or "监理",
                "remark": remark or "",
                "created_at": created_at,
            }
            ledger.append(writeoff)

            mark_closure_confirmed(
                inspection,
                section=sec,
                round_no=round_no,
                evidence_no=evidence_text or "",
                source=source_snapshot,
                writeoff_id=writeoff_id,
                operator=operator,
                remark=remark,
            )
            todo = self._upsert_todo(
                todos,
                section=sec,
                round_no=round_no,
                evidence_no=evidence_text or "",
                record=head,
                phase="accepted",
                writeoff=writeoff,
                inspection=inspection,
            )

            if selected is not None and int(selected.get("id", -1)) != int(head["id"]):
                basis = (
                    f"原选中记录 #{selected['id']} 已失效，沿同区同轮证据链采用可查的接续结果 "
                    f"#{head['id']}（{head.get('记录类型')} v{head.get('版本', 1)}，结论「{head.get('结论')}」），"
                    "未以已失效的旧记录为依据"
                )
            else:
                basis = (
                    f"采用闭水记录 #{head['id']}（{head.get('记录类型', '初测')} "
                    f"v{head.get('版本', 1)}，结论「{head.get('结论')}」）"
                )
            message = (
                f"{sec} {round_label(round_no)} 工序验收已凭闭水证据号 {evidence_text} 办理确认：{basis}；"
                f"验收单 {inspection.get('登记编号') or inspection['id']} 已确认，"
                f"核销台账仅记 1 次（#{writeoff_id}），处理结果已同步止水待办。"
            )
            return {
                "ok": True,
                "duplicate": False,
                "code": "ACCEPTED",
                "message": message,
                "writeoff": writeoff,
                "inspection": inspection,
                "source": source_snapshot,
                "todo": todo,
            }
