from django.db import models
from django.utils import timezone

from apps.accounts.models import Classroom, User


class Subject(models.Model):
    slug = models.SlugField(unique=True)
    name_en = models.CharField(max_length=80)
    name_ar = models.CharField(max_length=80, blank=True)
    icon = models.CharField(max_length=8, default="📘")
    color = models.CharField(max_length=9, default="#3b82f6")

    def name(self, lang):
        return self.name_ar if lang == "ar" and self.name_ar else self.name_en

    def __str__(self):
        return self.name_en


class Topic(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="topics")
    slug = models.SlugField()
    name_en = models.CharField(max_length=100)
    name_ar = models.CharField(max_length=100, blank=True)
    order = models.PositiveIntegerField(default=0)
    prerequisites = models.ManyToManyField("self", symmetrical=False, blank=True, related_name="unlocks")

    class Meta:
        ordering = ["subject", "order"]
        constraints = [models.UniqueConstraint(fields=["subject", "slug"], name="uniq_topic_slug")]

    def name(self, lang):
        return self.name_ar if lang == "ar" and self.name_ar else self.name_en

    def __str__(self):
        return f"{self.subject.name_en}: {self.name_en}"


class Lesson(models.Model):
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="lessons")
    title_en = models.CharField(max_length=140)
    title_ar = models.CharField(max_length=140, blank=True)
    body_en = models.TextField()
    body_ar = models.TextField(blank=True)
    minutes = models.PositiveIntegerField(default=8)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["topic", "order"]

    def title(self, lang):
        return self.title_ar if lang == "ar" and self.title_ar else self.title_en

    def body(self, lang):
        return self.body_ar if lang == "ar" and self.body_ar else self.body_en


class LessonProgress(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="lesson_progress")
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="progress")
    completed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "lesson"], name="uniq_lesson_progress")]


class LearningMaterial(models.Model):
    """Teacher/platform-published material attached to a topic or classroom."""
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="materials")
    classroom = models.ForeignKey(Classroom, null=True, blank=True, on_delete=models.CASCADE, related_name="materials")
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=160)
    text = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Folder(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="folders")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    name = models.CharField(max_length=80)
    subject = models.ForeignKey(Subject, null=True, blank=True, on_delete=models.SET_NULL)


class UploadedDocument(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="documents")
    folder = models.ForeignKey(Folder, null=True, blank=True, on_delete=models.SET_NULL, related_name="documents")
    subject = models.ForeignKey(Subject, null=True, blank=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=160)
    kind = models.CharField(max_length=8, default="note")  # pdf | txt | note
    file = models.FileField(upload_to="docs/%Y/%m/", blank=True)
    text = models.TextField(blank=True)
    status = models.CharField(max_length=10, default="ready")  # processing | ready | failed
    error = models.CharField(max_length=200, blank=True)
    chunk_count = models.PositiveIntegerField(default=0)
    summary = models.TextField(blank=True)
    summary_engine = models.CharField(max_length=120, blank=True)
    flagged = models.BooleanField(default=False)
    hidden = models.BooleanField(default=False)  # moderation
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class DocChunk(models.Model):
    document = models.ForeignKey(UploadedDocument, on_delete=models.CASCADE, related_name="chunks")
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    index = models.PositiveIntegerField()
    text = models.TextField()

    class Meta:
        ordering = ["document", "index"]
        indexes = [models.Index(fields=["owner", "document"])]


class Highlight(models.Model):
    document = models.ForeignKey(UploadedDocument, on_delete=models.CASCADE, related_name="highlights")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    text = models.CharField(max_length=500)
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class KnowledgeProfile(models.Model):
    student = models.OneToOneField(User, on_delete=models.CASCADE, related_name="knowledge_profile")
    overall_score = models.FloatField(default=0)
    learning_speed = models.FloatField(default=0)       # mean answer seconds relative to expected (1.0 = on par, lower faster)
    consistency = models.FloatField(default=0)          # share of last 14 days with activity
    streak_days = models.PositiveIntegerField(default=0)
    level = models.CharField(max_length=14, default="unassessed")
    updated_at = models.DateTimeField(auto_now=True)


class TopicMastery(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="mastery")
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="mastery")
    score = models.FloatField(default=0)        # 0..1 evidence-weighted accuracy shrunk to a prior
    confidence = models.FloatField(default=0)   # 0..1 how much evidence backs the score
    retention = models.FloatField(default=0)    # 0..1 predicted recall today (forgetting curve)
    stability_days = models.FloatField(default=3)
    attempts = models.PositiveIntegerField(default=0)
    correct = models.PositiveIntegerField(default=0)
    avg_seconds = models.FloatField(default=0)
    repeated_mistakes = models.PositiveIntegerField(default=0)
    seconds_spent = models.PositiveIntegerField(default=0)
    last_practiced = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "topic"], name="uniq_mastery")]
        indexes = [models.Index(fields=["student", "score"])]


class LearningActivity(models.Model):
    KINDS = ["lesson", "quiz", "diagnostic", "flashcards", "tutor", "reading", "plan"]
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="activities")
    kind = models.CharField(max_length=12)
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    seconds = models.PositiveIntegerField(default=0)
    score = models.FloatField(null=True, blank=True)
    meta = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["student", "-created_at"])]


class Assessment(models.Model):
    KINDS = [("diagnostic", "Diagnostic"), ("quiz", "Quiz"), ("exam", "Timed exam")]
    owner = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="assessments")
    kind = models.CharField(max_length=12, choices=KINDS, default="quiz")
    title = models.CharField(max_length=160)
    subject = models.ForeignKey(Subject, null=True, blank=True, on_delete=models.SET_NULL)
    time_limit_min = models.PositiveIntegerField(null=True, blank=True)
    source = models.CharField(max_length=24, default="bank")  # bank | ai | mixed
    engine = models.CharField(max_length=120, blank=True)
    questions = models.ManyToManyField("Question", through="AssessmentQuestion", related_name="assessments")
    created_at = models.DateTimeField(auto_now_add=True)


class Question(models.Model):
    KINDS = [("mcq", "Multiple choice"), ("tf", "True / false"), ("short", "Short answer"), ("problem", "Problem solving")]
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="questions")
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="questions")
    kind = models.CharField(max_length=8, choices=KINDS, default="mcq")
    text_en = models.TextField()
    text_ar = models.TextField(blank=True)
    options = models.JSONField(default=list, blank=True)         # mcq: list of strings; tf: ["True","False"]
    answer = models.CharField(max_length=200)                    # mcq/tf: index as str; short/problem: canonical answer
    accepted = models.JSONField(default=list, blank=True)        # short/problem: acceptable normalized answers
    explanation_en = models.TextField(blank=True)
    explanation_ar = models.TextField(blank=True)
    difficulty = models.PositiveSmallIntegerField(default=2)
    misconceptions = models.JSONField(default=dict, blank=True)  # option index -> misconception label
    source = models.CharField(max_length=10, default="bank")     # bank | ai | doc
    owner = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["topic", "difficulty"])]

    def text(self, lang):
        return self.text_ar if lang == "ar" and self.text_ar else self.text_en

    def explanation(self, lang):
        return self.explanation_ar if lang == "ar" and self.explanation_ar else self.explanation_en


class AssessmentQuestion(models.Model):
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["assessment", "question"], name="uniq_aq")]


class Assignment(models.Model):
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name="assignments")
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="assignments")
    title = models.CharField(max_length=160)
    instructions = models.TextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)


class QuizAttempt(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="attempts")
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="attempts")
    assignment = models.ForeignKey(Assignment, null=True, blank=True, on_delete=models.SET_NULL, related_name="attempts")
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    score = models.FloatField(null=True, blank=True)      # 0..1
    total_seconds = models.PositiveIntegerField(default=0)
    feedback = models.TextField(blank=True)               # teacher feedback
    feedback_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="given_feedback")

    class Meta:
        indexes = [models.Index(fields=["student", "-started_at"])]


class Answer(models.Model):
    attempt = models.ForeignKey(QuizAttempt, on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="answers")
    response = models.CharField(max_length=400, blank=True)
    is_correct = models.BooleanField(default=False)
    seconds = models.PositiveIntegerField(default=0)
    misconception = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["attempt", "question"])]


class StudyPlan(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="plans")
    title = models.CharField(max_length=140)
    start_date = models.DateField()
    end_date = models.DateField()
    daily_minutes = models.PositiveIntegerField(default=45)
    exam_date = models.DateField(null=True, blank=True)
    priorities = models.JSONField(default=dict, blank=True)   # subject_id -> weight 1..5
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class StudyTask(models.Model):
    KINDS = [("lesson", "Lesson"), ("practice", "Practice"), ("revision", "Revision"), ("quiz", "Quiz"), ("custom", "Custom")]
    plan = models.ForeignKey(StudyPlan, on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=KINDS, default="custom")
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    due_date = models.DateField(db_index=True)
    minutes = models.PositiveIntegerField(default=20)
    done = models.BooleanField(default=False)
    auto = models.BooleanField(default=False)
    reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["due_date", "id"]


class Flashcard(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="flashcards")
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    document = models.ForeignKey(UploadedDocument, null=True, blank=True, on_delete=models.CASCADE, related_name="flashcards")
    front = models.CharField(max_length=400)
    back = models.TextField()
    source = models.CharField(max_length=10, default="manual")  # manual | ai | doc
    ease = models.FloatField(default=2.5)
    interval_days = models.FloatField(default=0)
    repetitions = models.PositiveIntegerField(default=0)
    lapses = models.PositiveIntegerField(default=0)
    due_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_reviewed = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["student", "due_at"])]


class RevisionSchedule(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="revisions")
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE)
    due_at = models.DateTimeField(db_index=True)
    reason = models.CharField(max_length=120, blank=True)
    done = models.BooleanField(default=False)
    notified = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "topic"], condition=models.Q(done=False), name="uniq_open_revision")]


class LearningRecommendation(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="recommendations")
    kind = models.CharField(max_length=16)
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=200)
    reason = models.CharField(max_length=300)
    priority = models.PositiveSmallIntegerField(default=50)
    url = models.CharField(max_length=200, blank=True)
    dismissed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-priority", "-created_at"]
