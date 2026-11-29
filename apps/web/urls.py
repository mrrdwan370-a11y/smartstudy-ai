from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views as v

urlpatterns = [
    path("", v.landing, name="landing"),
    path("lang/<str:code>/", v.set_lang),
    path("theme/<str:mode>/", v.set_theme),
    path("login/", v.login_view, name="login"),
    path("logout/", v.logout_view, name="logout"),
    path("register/", v.register, name="register"),
    path("verify/<str:token>/", v.verify_email),
    path("resend-verification/", v.resend_verification),
    path("auth/google/", v.google_start),
    path("auth/google/callback/", v.google_callback),
    path("password-reset/", auth_views.PasswordResetView.as_view(template_name="web/auth/reset.html", email_template_name="web/auth/reset_email.txt",
                                                                 success_url=reverse_lazy("reset_sent")), name="password_reset"),
    path("password-reset/sent/", auth_views.PasswordResetDoneView.as_view(template_name="web/auth/reset_sent.html"), name="reset_sent"),
    path("reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(template_name="web/auth/reset_confirm.html", success_url=reverse_lazy("login")), name="password_reset_confirm"),
    path("contact/", v.contact),
    path("privacy/", v.privacy),
    path("consent/<str:token>/", v.grant_consent),
    path("app/", v.app_home, name="app_home"),
    path("app/profile/", v.profile),
    path("app/billing/", v.billing),
    path("app/support/", v.support),
    path("app/notifications/", v.notifications_page),
    # student
    path("app/tutor/", v.tutor),
    path("app/diagnostic/", v.diagnostic),
    path("app/quiz/", v.quiz),
    path("app/learn/", v.learn),
    path("app/topic/<int:pk>/", v.topic_page),
    path("app/topic/<int:pk>/complete/", v.complete_lesson),
    path("app/planner/", v.planner),
    path("app/library/", v.library),
    path("app/library/<int:pk>/", v.library_doc),
    path("app/revision/", v.revision),
    path("app/analytics/", v.analytics),
    path("app/attempt/<int:pk>/", v.attempt_page),
    path("app/assignments/", v.my_assignments),
    path("app/assignments/join/", v.join_class),
    # teacher
    path("app/teacher/", v.teacher_home),
    path("app/teacher/class/<int:pk>/", v.teacher_class),
    path("app/teacher/student/<int:pk>/", v.student_report),
    path("app/teacher/feedback/<int:pk>/", v.give_feedback),
    # parent
    path("app/parent/", v.parent_home),
    path("app/parent/link/", v.parent_link),
    path("app/parent/unlink/<int:pk>/", v.parent_unlink),
    # institution
    path("app/institution/", v.institution_home),
    # admin
    path("app/admin/", v.admin_home),
    path("app/admin/users/", v.admin_users),
    path("app/admin/ai/", v.admin_ai),
    path("app/admin/audit/", v.admin_audit),
    path("app/admin/moderation/", v.admin_moderation),
    path("app/admin/support/", v.admin_support),
    path("app/admin/subscriptions/", v.admin_subscriptions),
    path("app/admin/system/", v.admin_system),
]
