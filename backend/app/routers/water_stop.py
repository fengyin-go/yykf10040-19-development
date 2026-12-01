"""止水节点-闭水证据路由：按区段/轮次查找、登记/更正/补测、凭证据号核销。

路由层只做参数接线，所有校验与状态流转都在 ``WaterStopService`` 内完成。
本路由必须在通用资源路由之前注册：``/api/water_stop/closures`` 与
``/api/{module}/{entry_id}`` 同形，先注册才能命中专用入口。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services import service_for
from app.services.water_stop import ClosureBusinessError

router = APIRouter(prefix="/api/water_stop", tags=["止水闭水核销"])
# 兼容「工序验收侧凭证据号确认」的入口形态：POST /api/inspection/closure-accept。
inspection_alias_router = APIRouter(prefix="/api/inspection", tags=["工序验收-闭水核销"])


class ClosureValuesPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None
    operator: str | None = None


class CorrectionPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    operator: str | None = None
    remark: str | None = None


class ClosureAcceptPayload(BaseModel):
    section: str
    round: str | int
    evidence_no: str | None = None
    closure_id: int | None = None
    application_id: int | None = None
    operator: str | None = "监理"
    remark: str | None = None


def _service():
    service = service_for("water_stop")
    assert service is not None
    return service


def _business_error(exc: ClosureBusinessError) -> dict[str, Any]:
    """沿用全站约定：业务拒绝返回 200 + ok=false，由前端按 message 提示。"""
    return {"ok": False, "message": str(exc), "code": exc.code, **exc.extra}


@router.get("/closures")
def search_closures(
    section: str | None = None,
    round: str | None = None,
    evidence: str | None = None,
    include_invalid: bool = False,
) -> dict[str, Any]:
    try:
        return _service().search_closures(
            section=section,
            round=round,
            evidence=evidence,
            include_invalid=include_invalid,
        )
    except ClosureBusinessError as exc:
        return _business_error(exc)


@router.post("/closures")
def register_closure(payload: ClosureValuesPayload) -> dict[str, Any]:
    try:
        return _service().register_closure(
            payload.values, remark=payload.remark, operator=payload.operator
        )
    except ClosureBusinessError as exc:
        return _business_error(exc)


@router.post("/closures/{closure_id}/correct")
def correct_closure(closure_id: int, payload: CorrectionPayload) -> dict[str, Any]:
    try:
        return _service().correct_closure(
            closure_id, payload.values, operator=payload.operator, remark=payload.remark
        )
    except ClosureBusinessError as exc:
        return _business_error(exc)


@router.post("/closures/{closure_id}/retest")
def register_retest(closure_id: int, payload: CorrectionPayload) -> dict[str, Any]:
    try:
        return _service().register_retest(
            closure_id, payload.values, operator=payload.operator, remark=payload.remark
        )
    except ClosureBusinessError as exc:
        return _business_error(exc)


@router.get("/writeoffs")
def list_writeoffs() -> dict[str, Any]:
    return _service().list_writeoffs()


def _accept_closure(payload: ClosureAcceptPayload) -> dict[str, Any]:
    try:
        return _service().accept_closure(
            section=payload.section,
            round=payload.round,
            evidence_no=payload.evidence_no,
            closure_id=payload.closure_id,
            application_id=payload.application_id,
            operator=payload.operator,
            remark=payload.remark,
        )
    except ClosureBusinessError as exc:
        return _business_error(exc)


@router.post("/acceptance")
def accept_closure(payload: ClosureAcceptPayload) -> dict[str, Any]:
    return _accept_closure(payload)


@inspection_alias_router.post("/closure-accept")
def inspection_closure_accept(payload: ClosureAcceptPayload) -> dict[str, Any]:
    return _accept_closure(payload)
