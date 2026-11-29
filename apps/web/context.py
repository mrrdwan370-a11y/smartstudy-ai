import json

from django.conf import settings

from .ar import AR


def common(request):
    u = request.user
    lang = getattr(request, "lang", "en")
    ctx = {"lang": lang, "dir": "rtl" if lang == "ar" else "ltr", "deployment_mode": settings.DEPLOYMENT_MODE,
           "theme": (u.theme if u.is_authenticated else request.COOKIES.get("theme", "light")) or "light",
           "i18n_json": json.dumps(AR if lang == "ar" else {}, ensure_ascii=False),
           "google_enabled": bool(settings.GOOGLE_CLIENT_ID), "email_configured": settings.EMAIL_CONFIGURED,
           "payment_configured": bool(settings.PAYMENT_PROVIDER and settings.STRIPE_SECRET_KEY)}
    if u.is_authenticated:
        from apps.billing.entitlements import plan_info
        ctx["plan"] = plan_info(u)
        ctx["unread"] = u.notifications.filter(read=False).count()
    return ctx
