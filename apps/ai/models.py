from django.db import models

from apps.accounts.models import User


class AIConversation(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="ai_conversations")
    title = models.CharField(max_length=160, default="New chat")
    mode = models.CharField(max_length=16, default="intermediate")
    subject = models.ForeignKey("learning.Subject", null=True, blank=True, on_delete=models.SET_NULL)
    language = models.CharField(max_length=2, default="en")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]


class AIMessage(models.Model):
    conversation = models.ForeignKey(AIConversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10)  # user | assistant
    content = models.TextField()
    sources = models.JSONField(default=list, blank=True)
    engine = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class AIUsage(models.Model):
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="ai_usage")
    feature = models.CharField(max_length=24, db_index=True)
    engine = models.CharField(max_length=120, blank=True)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=5, default=0)
    ok = models.BooleanField(default=True)
    error = models.CharField(max_length=200, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
