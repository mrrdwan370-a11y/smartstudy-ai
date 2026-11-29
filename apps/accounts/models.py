import secrets
from datetime import date

from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils import timezone


def new_token():
    return secrets.token_urlsafe(32)


def new_code(n=8):
    return secrets.token_hex(n // 2).upper()


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("email required")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("role", User.ADMIN)
        return self.create_user(email, password, **extra)


class User(AbstractUser):
    STUDENT, TEACHER, PARENT, INSTITUTION, ADMIN = "student", "teacher", "parent", "institution", "admin"
    ROLES = [(STUDENT, "Student"), (TEACHER, "Teacher"), (PARENT, "Parent"), (INSTITUTION, "Institution admin"), (ADMIN, "Platform admin")]
    CONSENT = [("not_required", "Not required"), ("pending", "Pending"), ("granted", "Granted")]
    username = None
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=120)
    role = models.CharField(max_length=16, choices=ROLES, default=STUDENT, db_index=True)
    language = models.CharField(max_length=2, default="en")
    theme = models.CharField(max_length=5, default="light")
    birth_date = models.DateField(null=True, blank=True)
    email_verified = models.BooleanField(default=False)
    google_sub = models.CharField(max_length=64, blank=True, db_index=True)
    consent_status = models.CharField(max_length=14, choices=CONSENT, default="not_required")
    parent_email = models.EmailField(blank=True)
    is_demo = models.BooleanField(default=False)
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()
    first_name = last_name = None

    def __str__(self):
        return self.full_name or self.email

    @property
    def age(self):
        if not self.birth_date:
            return None
        t = date.today()
        return t.year - self.birth_date.year - ((t.month, t.day) < (self.birth_date.month, self.birth_date.day))

    @property
    def is_minor(self):
        return self.age is not None and self.age < 18

    @property
    def is_platform_admin(self):
        return self.role == self.ADMIN or self.is_superuser


class Institution(models.Model):
    name = models.CharField(max_length=160)
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="owned_institutions")
    country = models.CharField(max_length=60, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class StudentProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="student_profile")
    institution = models.ForeignKey(Institution, null=True, blank=True, on_delete=models.SET_NULL, related_name="students")
    grade_level = models.CharField(max_length=40, blank=True)
    goals = models.TextField(blank=True)
    daily_goal_minutes = models.PositiveIntegerField(default=45)
    link_code = models.CharField(max_length=12, unique=True, default=new_code)
    share_with_parents = models.BooleanField(default=True)
    diagnostic_done = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class TeacherProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="teacher_profile")
    institution = models.ForeignKey(Institution, null=True, blank=True, on_delete=models.SET_NULL, related_name="teachers")
    bio = models.CharField(max_length=300, blank=True)


class ParentProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="parent_profile")
    phone = models.CharField(max_length=30, blank=True)


class ParentLink(models.Model):
    parent = models.ForeignKey(User, on_delete=models.CASCADE, related_name="child_links")
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="parent_links")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["parent", "student"], name="uniq_parent_student")]


class Classroom(models.Model):
    institution = models.ForeignKey(Institution, null=True, blank=True, on_delete=models.CASCADE, related_name="classrooms")
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name="classrooms")
    name = models.CharField(max_length=120)
    subject = models.ForeignKey("learning.Subject", null=True, blank=True, on_delete=models.SET_NULL)
    join_code = models.CharField(max_length=12, unique=True, default=new_code)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Enrollment(models.Model):
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name="enrollments")
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="enrollments")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["classroom", "student"], name="uniq_enrollment")]


class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=30, default="info")
    title = models.CharField(max_length=160)
    body = models.CharField(max_length=400, blank=True)
    url = models.CharField(max_length=200, blank=True)
    read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["user", "read", "-created_at"])]
        ordering = ["-created_at"]


class AuditLog(models.Model):
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_entries")
    action = models.CharField(max_length=60, db_index=True)
    target = models.CharField(max_length=160, blank=True)
    meta = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class SupportTicket(models.Model):
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="tickets")
    email = models.EmailField(blank=True)
    subject = models.CharField(max_length=160)
    body = models.TextField()
    status = models.CharField(max_length=10, default="open", choices=[("open", "Open"), ("closed", "Closed")])
    reply = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class EmailToken(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    purpose = models.CharField(max_length=12)  # verify | consent
    token = models.CharField(max_length=64, unique=True, default=new_token)
    created_at = models.DateTimeField(auto_now_add=True)
    used = models.BooleanField(default=False)


def audit(actor, action, target="", request=None, **meta):
    ip = None
    if request is not None:
        ip = (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR")) or None
    try:
        AuditLog.objects.create(actor=actor if getattr(actor, "pk", None) else None, action=action, target=str(target)[:160], meta=meta, ip=ip)
    except Exception:
        pass
