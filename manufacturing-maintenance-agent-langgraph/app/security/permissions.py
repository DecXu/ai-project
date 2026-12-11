"""权限控制：审批等敏感操作需要具备对应角色。

保持轻量：以"角色"判断是否允许操作，便于演示 RBAC（不做真实鉴权）。
"""

from __future__ import annotations

# 角色 -> 允许的动作
_ROLE_ACTIONS: dict[str, set[str]] = {
    "maintenance_approver": {"approve", "reject", "view"},
    "maintenance_engineer": {"create_ticket", "view"},
    "operator": {"view"},
    "admin": {"approve", "reject", "create_ticket", "view"},
}

# 动作 -> 所需角色（具备其一即可）
_ACTION_ROLES: dict[str, set[str]] = {
    "approve": {"maintenance_approver", "admin"},
    "reject": {"maintenance_approver", "admin"},
    "create_ticket": {"maintenance_engineer", "admin"},
    "view": {"maintenance_approver", "maintenance_engineer", "operator", "admin"},
}


class PermissionDenied(Exception):
    def __init__(self, action: str, role: str):
        super().__init__(f"角色 {role} 无权执行动作 {action}")
        self.action = action
        self.role = role


def can(role: str | None, action: str) -> bool:
    if not role:
        return False
    if action in _ROLE_ACTIONS.get(role, set()):
        return True
    return role in _ACTION_ROLES.get(action, set())


def require(role: str | None, action: str) -> None:
    if not can(role, action):
        raise PermissionDenied(action, role or "anonymous")
