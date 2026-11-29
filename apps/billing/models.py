from django.db import models

from apps.accounts.models import Institution, User

PLANS = {
    "free": {"name": "Free", "price": 0, "ai_per_day": 10, "quizzes_per_day": 3, "plans": 1, "docs": 5, "smart_revision": False,
             "advanced_analytics": False, "teacher_tools": False},
    "pro": {"name": "Student Pro", "price": 9, "ai_per_day": 200, "quizzes_per_day": 60, "plans": 50, "docs": 100, "smart_revision": True,
            "advanced_analytics": True, "teacher_tools": False},
    "institution": {"name": "Institution", "price": 99, "ai_per_day": 1000, "quizzes_per_day": 300, "plans": 100, "docs": 500,
                    "smart_revision": True, "advanced_analytics": True, "teacher_tools": True},
}


class Subscription(models.Model):
    user = models.OneToOneField(User, null=True, blank=True, on_delete=models.CASCADE, related_name="subscription")
    institution = models.OneToOneField(Institution, null=True, blank=True, on_delete=models.CASCADE, related_name="subscription")
    plan = models.CharField(max_length=12, default="free", choices=[(k, v["name"]) for k, v in PLANS.items()])
    status = models.CharField(max_length=12, default="active")
    provider = models.CharField(max_length=12, blank=True)
    provider_ref = models.CharField(max_length=120, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(user__isnull=False) | models.Q(institution__isnull=False), name="sub_has_owner")]


class Payment(models.Model):
    STATUS = [("requested", "Requested (no provider configured)"), ("pending", "Pending"), ("paid", "Paid"), ("failed", "Failed")]
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="payments")
    plan = models.CharField(max_length=12)
    amount_cents = models.PositiveIntegerField(default=0)
    currency = models.CharField(max_length=3, default="usd")
    status = models.CharField(max_length=10, choices=STATUS, default="requested")
    provider = models.CharField(max_length=12, blank=True)
    provider_ref = models.CharField(max_length=120, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
