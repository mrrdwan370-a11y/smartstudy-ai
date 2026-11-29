# Adaptive engine (apps/learning/engine.py)
- Topic mastery = (sum of weighted correct + prior) / (sum of weights + prior weight). Weight grows with question difficulty and decays with answer age.
- Level: <40 beginner, <70 intermediate, else advanced (unassessed with no data).
- Retention: exponential forgetting curve from last practice and stability; predicted recall below a threshold marks a topic as fading.
- Next question difficulty: near current mastery; easier after misses, harder after streaks; previously missed questions are re-queued.
- Spaced revision: SM-2 (ease factor, interval, repetitions).
- Planner: due flashcards first, then weakest topics weighted by subject priority, quiz every third day; `adjust_plan` rebuilds after each quiz.
- Recommendations: weak topics, fading topics, next lesson.
All numbers are computed from stored answers; nothing is hard-coded.
