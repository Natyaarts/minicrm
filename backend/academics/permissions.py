"""
Module permission for Academic Tasks, following core.permissions.DynamicRolePermission /
users.permissions.ModulePermission: SUPER_ADMIN / superuser pass, everyone else needs a RolePermission row for
module ACADEMIC_TASKS with the right flag. Two additions:

1. A role gate: only admin and academic roles get in at all, so a stray RolePermission row given to e.g. SALES
   still does not open the module.
2. Action-aware flags: status changes, comments and attachments are "edit" operations on an existing task (TEACHER /
   MENTOR have view+edit only), not "add".
"""
from rest_framework import permissions

from users.models import RolePermission

from .access import MODULE, access_level, permission_role

METHOD_TO_FLAG = {
    'GET': 'can_view', 'HEAD': 'can_view', 'OPTIONS': 'can_view',
    'POST': 'can_add',
    'PUT': 'can_edit', 'PATCH': 'can_edit',
    'DELETE': 'can_delete',
}

# (action, method) -> flag, for actions whose writes are edits of an existing task
ACTION_FLAGS = {
    ('set_status', 'POST'): 'can_edit',
    ('comments', 'POST'): 'can_edit',
    ('attachments', 'POST'): 'can_edit',
    ('attachment_detail', 'DELETE'): 'can_edit',
}


class AcademicTasksPermission(permissions.BasePermission):
    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if access_level(user) is None:
            return False
        if user.is_superuser or user.role == 'SUPER_ADMIN':
            return True
        action = getattr(view, 'action', None)
        flag = ACTION_FLAGS.get((action, request.method)) or METHOD_TO_FLAG.get(request.method)
        if not flag:
            return False
        return RolePermission.objects.filter(role=permission_role(user), module=MODULE, **{flag: True}).exists()
