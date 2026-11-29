"""Render-time localisation of server-generated strings (recommendations, planner tasks, chart labels).
The English text is stored; the Arabic is produced when it is rendered, so it follows the active language."""
import re

from apps.learning.models import Topic

DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
DAYS = {"Mon": "الاثنين", "Tue": "الثلاثاء", "Wed": "الأربعاء", "Thu": "الخميس", "Fri": "الجمعة", "Sat": "السبت", "Sun": "الأحد"}
MONTHS = {"Jan": "يناير", "Feb": "فبراير", "Mar": "مارس", "Apr": "أبريل", "May": "مايو", "Jun": "يونيو", "Jul": "يوليو", "Aug": "أغسطس",
          "Sep": "سبتمبر", "Oct": "أكتوبر", "Nov": "نوفمبر", "Dec": "ديسمبر"}
# (regex, Arabic template). {topic} placeholders are matched as (.+) and mapped through the topic catalog.
PATTERNS = [
    (r"Exam prep: next (?P<n>\d+) days", "التحضير للامتحان: {n} أيام قادمة"),
    (r"Plan for (?P<d>.+)", "خطة {d}"),
    (r"Study plan: next (?P<n>\d+) days", "خطة الدراسة: {n} أيام قادمة"),
    (r"Take the diagnostic assessment", "ابدأ التقييم التشخيصي"),
    (r"We need evidence across several topics before building your plan\.", "نحتاج إلى نتائج في عدة موضوعات قبل بناء خطتك."),
    (r"Practice: (?P<t>.+)", "تدرّب: {t}"),
    (r"Practice (?P<t>.+)", "تدرّب على {t}"),
    (r"Quiz: (?P<t>.+)", "اختبار: {t}"),
    (r"Learn: (?P<t>.+)", "تعلّم: {t}"),
    (r"Revise: (?P<t>.+)", "راجع: {t}"),
    (r"Stretch: (?P<t>.+)", "تحدٍّ: {t}"),
    (r"Refresh (?P<t>.+)", "جدّد معلوماتك في {t}"),
    (r"Start (?P<t>.+)", "ابدأ {t}"),
    (r"Review (?P<n>\d+) due flashcards", "راجع {n} بطاقة مستحقة"),
    (r"Review (?P<n>\d+) flashcards", "راجع {n} بطاقة"),
    (r"Mastery is (?P<n>\d+)% \(below (?P<m>\d+)%\)(?:; (?P<r>\d+) repeated mistakes)?", "الإتقان {n}٪ (أقل من {m}٪)"),
    (r"Mastery (?P<n>\d+)%: weak area", "الإتقان {n}٪: منطقة ضعف"),
    (r"Mastery (?P<n>\d+)%: harder questions", "الإتقان {n}٪: أسئلة أصعب"),
    (r"Predicted recall has dropped to (?P<n>\d+)%", "انخفض التذكّر المتوقع إلى {n}٪"),
    (r"Predicted recall (?P<n>\d+)%", "التذكّر المتوقع {n}٪"),
    (r"retention (?P<n>\d+)%", "الاحتفاظ {n}٪"),
    (r"Spaced repetition: reviewing now keeps them in long-term memory\.", "التكرار المتباعد: المراجعة الآن تبقيها في الذاكرة طويلة المدى."),
    (r"Prerequisites are covered; this is the natural next topic\.", "المتطلبات السابقة مكتملة؛ هذا هو الموضوع التالي المناسب."),
    (r"Check progress every third day", "تحقّق من تقدمك كل ثلاثة أيام"),
    (r"Spaced-repetition cards coming due", "بطاقات التكرار المتباعد المستحقة قريباً"),
    (r"Not yet assessed or studied", "لم يُقيَّم أو يُدرَس بعد"),
]
COMPILED = [(re.compile(p + r"$"), a) for p, a in PATTERNS]


def _topics():
    return {t.name_en: t.name_ar for t in Topic.objects.all() if t.name_ar}


def _one(s, topics):
    for rx, ar in COMPILED:
        m = rx.match(s)
        if m:
            g = {k: (v or "") for k, v in m.groupdict().items()}
            if "t" in g:
                g["t"] = topics.get(g["t"], g["t"])
            if "d" in g:
                g["d"] = ddate_str(g["d"])
            for k in ("n", "m", "r"):
                if k in g:
                    g[k] = g[k].translate(DIGITS)
            out = ar.format(**g)
            if g.get("r"):
                out += f"؛ {g['r']} أخطاء متكررة"
            return out
    return s


def dyn(text, lang):
    """'Practice Motion and speed' -> Arabic when lang == 'ar'; also handles the ' (exam in 3d)' suffix."""
    if lang != "ar" or not text:
        return text
    topics = _topics()
    suffix = ""
    m = re.search(r" \(exam in (\d+)d\)$", text)
    if m:
        text, suffix = text[:m.start()], f" (الامتحان بعد {m.group(1).translate(DIGITS)} يوم)"
    return _one(text, topics) + suffix


def ddate(dt, fmt, lang):
    """strftime that gives Arabic day/month names and digits in Arabic mode."""
    s = dt.strftime(fmt)
    if lang != "ar":
        return s
    for k, v in {**DAYS, **MONTHS}.items():
        s = re.sub(r"\b" + k + r"\b", v, s)
    return s.translate(DIGITS)


def ddate_str(s):
    for k, v in MONTHS.items():
        s = re.sub(r"\b" + k + r"\b", v, s)
    return s.translate(DIGITS)
