"""施工作业日志台 后端服务入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8000
健康检查：GET /api/health
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import ROUTERS
from app.routers.water_stop import inspection_alias_router, router as water_stop_router
from app.store import store

app = FastAPI(title="施工作业日志台", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查：确认服务已经监听、示例数据已经就绪。"""
    return {"ok": True, "app": settings.app_name, "modules": len(store.module_names())}


@app.get("/api/overview")
def overview() -> dict[str, object]:
    """运营概览：把各业务模块的待处理量汇总成看板卡片。"""
    return store.overview()


# 止水闭水专用入口（/api/water_stop/closures、/acceptance 等）与通用
# /api/{module}/{entry_id} 同形，必须先注册，避免被动态详情路由按 int 拦截。
app.include_router(water_stop_router)
# 工序验收侧的凭号确认别名：POST /api/inspection/closure-accept。
app.include_router(inspection_alias_router)

# 资源路由含 /api/{module}，必须放在 health / overview 之后注册，
# 否则固定路径会被动态路径抢先匹配。
for module in ROUTERS:
    app.include_router(module.router)
