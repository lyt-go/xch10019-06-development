"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, sample_flow

# 专用路由放在通用资源路由之前，固定路径优先于 /api/{module} 动态匹配。
ROUTERS = [sample_flow, resource]
