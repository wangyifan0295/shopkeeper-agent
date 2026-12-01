"""
FastAPI 应用入口

负责创建后端应用实例，注册应用生命周期函数，并把各业务模块中的 router
挂载到同一个 app 上。HTTP 请求会先进入这里创建的 app，再按路由分发到
具体的接口处理函数。
"""

import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded

from app.api.admin_dependencies import limiter
from app.api.lifespan import lifespan
from app.api.routers.admin_router import admin_auth_router, admin_router
from app.api.routers.agui_router import agui_router
from app.api.routers.predict_router import predict_router
from app.api.routers.stats_router import stats_router
from app.core.context import request_id_ctx_var

# lifespan 交给 FastAPI 管理，用于在服务启动和关闭时统一初始化与释放外部客户端
app = FastAPI(lifespan=lifespan)

# slowapi 限流器：管理端登录等敏感接口的速率限制（内存存储，单进程场景）
app.state.limiter = limiter


# 限流触发时返回统一的 429 JSON 响应
async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded):
    """slowapi 限流异常处理器：把 429 包装成与业务错误同构的 JSON 响应"""
    return JSONResponse({"detail": "请求过于频繁，请稍后再试"}, status_code=429)


app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)


# 把 AG-UI 协议查询路由注册进应用；没有挂载时，/docs 和真实 HTTP 请求都访问不到该接口
app.include_router(agui_router)

# 数据统计只读路由：选手榜 / 选手详情 / 棋手榜，不走 LLM 问数链路
app.include_router(stats_router)

# 胜率预测路由：OpenSkill + Plackett-Luce 概率预测与可选 AI 赛前点评
app.include_router(predict_router)

# 管理端路由：认证（含限流的登录）+ 业务（统一挂 require_admin 守卫）
app.include_router(admin_auth_router)
app.include_router(admin_router)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    # 请求被处理之前
    request_id = uuid.uuid4()
    request_id_ctx_var.set(request_id)
    response = await call_next(request)
    # 请求被处理之后
    return response
