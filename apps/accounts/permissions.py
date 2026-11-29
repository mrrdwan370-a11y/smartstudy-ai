from .models import Classroom, Enrollment, ParentLink, User


def can_view_student(viewer, student):
    """Single authorization rule for reading another user's learning data."""
    if not viewer.is_authenticated or student.role != User.STUDENT:
        return False
    if viewer.pk == student.pk or viewer.is_platform_admin:
        return True
    if viewer.role == User.TEACHER:
        return Enrollment.objects.filter(student=student, classroom__teacher=viewer).exists()
    if viewer.role == User.PARENT:
        sp = getattr(student, "student_profile", None)
        return ParentLink.objects.filter(parent=viewer, student=student, active=True).exists() and (sp is None or sp.share_with_parents)
    if viewer.role == User.INSTITUTION:
        sp = getattr(student, "student_profile", None)
        return bool(sp and sp.institution and sp.institution.owner_id == viewer.pk)
    return False


def role_required(*roles):
    from functools import wraps
    from django.contrib.auth.decorators import login_required
    from django.core.exceptions import PermissionDenied

    def deco(fn):
        @wraps(fn)
        @login_required
        def wrapper(request, *a, **kw):
            if request.user.role not in roles and not request.user.is_platform_admin:
                raise PermissionDenied
            return fn(request, *a, **kw)
        return wrapper
    return deco
