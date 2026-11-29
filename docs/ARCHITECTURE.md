# Architecture
Django 5 monolith, apps: `accounts` (users, roles, institutions, consent, audit), `learning` (content, assessments, mastery engine, planner, revision), `ai` (providers, tutor, quiz generation, RAG), `billing` (plans, entitlements, payments), `api` (DRF, /api/v1/), `web` (server-rendered UI, i18n AR/EN, RTL CSS).

Request flow: browser -> Django views / DRF -> services (`engine.py`, `ai/services.py`) -> DB. Long jobs (document processing, reminders) go through `apps.learning.tasks.run`: Celery when `REDIS_URL` is set, synchronous otherwise.

AI layer: `providers.py` talks to any OpenAI-compatible API with a comma-separated model fallback chain (or Ollama). On failure the tutor returns a labelled offline reply with source passages. Generated questions are schema-validated before saving. Every call is logged in `AIUsage`.

Security: role checks in `accounts/permissions.py`, per-student visibility rules (parent link + sharing flag, teacher enrollment, institution), audit log on sensitive views, login throttling, upload type/size checks, CSRF, secure cookies on HTTPS.

Models (30): User, Institution, StudentProfile, TeacherProfile, ParentProfile, ParentLink, Classroom, Enrollment, Notification, AuditLog, SupportTicket, EmailToken, Subject, Topic, Lesson, LessonProgress, LearningMaterial, Folder, UploadedDocument, DocChunk, Highlight, KnowledgeProfile, TopicMastery, LearningActivity, Assessment, Question, AssessmentQuestion, Assignment, QuizAttempt, Answer, StudyPlan, StudyTask, Flashcard, RevisionSchedule, LearningRecommendation, AIConversation, AIMessage, AIUsage, Subscription, Payment.
