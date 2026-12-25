from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ai import get_active_ai_client

logger = logging.getLogger(__name__)


def _build_fallback_roadmap(total_weeks: int) -> dict:
    weeks_per_phase = 4
    total_weeks = max(total_weeks, 1)
    phases = []
    week_num = 1

    phase_configs = [
        ("Foundation", "Build core understanding of fundamentals"),
        ("Skill Building", "Deepen knowledge through structured practice"),
        ("Advanced Topics", "Tackle complex concepts and real-world scenarios"),
        ("Revision & Mastery", "Consolidate learning with mock tests and review"),
    ]

    for phase_title, phase_desc in phase_configs:
        if week_num > total_weeks:
            break
        phase_weeks = []
        for i in range(min(weeks_per_phase, total_weeks - week_num + 1)):
            phase_weeks.append({
                "week_number": week_num,
                "title": f"{phase_title} - Week {i + 1}",
                "tasks": [
                    {"task_text": f"Review key {phase_title.lower()} topics", "category": "study", "time_estimate": 45},
                    {"task_text": "Practice with exercises and problems", "category": "practice", "time_estimate": 60},
                    {"task_text": "Track progress and adjust study plan", "category": "review", "time_estimate": 15},
                ],
            })
            week_num += 1
        phases.append({"title": phase_title, "description": phase_desc, "weeks": phase_weeks})

    remaining = total_weeks - week_num + 1
    if remaining > 0:
        extra_weeks = []
        for i in range(remaining):
            extra_weeks.append({
                "week_number": week_num,
                "title": f"Review Week {i + 1}",
                "tasks": [
                    {"task_text": "Review weak areas and past mistakes", "category": "review", "time_estimate": 45},
                    {"task_text": "Take a full-length mock test", "category": "mock_test", "time_estimate": 120},
                    {"task_text": "Analyze results and refine strategy", "category": "review", "time_estimate": 30},
                ],
            })
            week_num += 1
        phases.append({"title": "Final Review", "description": "Consolidate everything before the target date", "weeks": extra_weeks})

    return {"phases": phases}


FALLBACK_ROADMAP_CACHE: dict[int, dict] = {}


def _get_fallback_roadmap(total_weeks: int) -> dict:
    if total_weeks not in FALLBACK_ROADMAP_CACHE:
        FALLBACK_ROADMAP_CACHE[total_weeks] = _build_fallback_roadmap(total_weeks)
    # Deep copy: callers must not mutate the cached template.
    return json.loads(json.dumps(FALLBACK_ROADMAP_CACHE[total_weeks]))


async def _call_ai(system_prompt: str, user_prompt: str, db: AsyncSession, max_tokens: int = 2048) -> dict | None:
    client, model, default_max = await get_active_ai_client(db)
    if not client:
        logger.warning("No active AI provider for onboarding, using fallback")
        return None

    try:
        kwargs = dict(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=max_tokens,
            temperature=0.7,
            response_format={"type": "json_object"},
        )
        resp = await client.chat.completions.create(**kwargs)
        raw = resp.choices[0].message.content
        return json.loads(raw)
    except Exception as exc:
        logger.warning("AI onboarding call failed: %s", exc)
        return None


async def generate_onboarding_questions(goal: str, current_answers: dict) -> dict:
    return {"onboarding_complete": True, "questions": []}


async def evaluate_completion(goal: str, answers: dict) -> dict:
    return {"onboarding_complete": True}


def _minutes(value) -> int:
    try:
        return max(5, min(int(float(str(value).split()[0])), 600))
    except (TypeError, ValueError, IndexError):
        return 60


def _normalize_phases(result: dict) -> list[dict]:
    """Keep only well-formed weeks/tasks from an AI response."""
    phases = []
    for phase in result.get("phases") or []:
        if not isinstance(phase, dict):
            continue
        weeks = []
        for w in phase.get("weeks") or []:
            if not isinstance(w, dict):
                continue
            tasks = [
                {
                    "task_text": str(t["task_text"])[:2000],
                    "category": str(t.get("category") or "study")[:100],
                    "time_estimate": _minutes(t.get("time_estimate")),
                }
                for t in (w.get("tasks") or [])
                if isinstance(t, dict) and str(t.get("task_text") or "").strip()
            ]
            if tasks:
                weeks.append({"title": str(w.get("title") or "Study week")[:200],
                              "description": str(w.get("description") or ""), "tasks": tasks})
        if weeks:
            phases.append({"title": str(phase.get("title") or "Phase")[:200], "weeks": weeks})
    return phases


def _fit_to_weeks(phases: list[dict], total_weeks: int) -> list[dict]:
    """Trim or pad the plan to exactly ``total_weeks`` weeks, numbered 1..N.

    The AI often returns too few weeks (or duplicate week numbers); missing
    weeks are filled from the template's review weeks.
    """
    out: list[dict] = []
    count = 0
    for phase in phases:
        weeks = []
        for w in phase["weeks"]:
            if count >= total_weeks:
                break
            count += 1
            weeks.append({**w, "week_number": count})
        if weeks:
            out.append({**phase, "weeks": weeks})
    if count < total_weeks:
        filler = _build_fallback_roadmap(total_weeks)["phases"][-1]["weeks"][-1]
        extra = []
        while count < total_weeks:
            count += 1
            extra.append({**filler, "title": f"Review & Practice - Week {count}", "week_number": count})
        out.append({"title": "Review & Practice", "weeks": extra})
    return out


async def generate_onboarding_roadmap(goal: str, all_answers: dict, db: AsyncSession) -> tuple[dict, bool]:
    """Return ``(roadmap, ai_generated)``.

    ``all_answers["duration_weeks"]`` sets the plan length. ``ai_generated`` is
    False when the generic template was used, so callers can tell the user.
    """
    total_weeks = max(int(all_answers.get("duration_weeks") or 4), 1)
    system_prompt = f"""You are an expert preparation strategist that supports ANY preparation goal.
Generate a complete personalized preparation roadmap based on the user's goal and profile.

Rules:
1. Support ALL preparation goals (exams, interviews, certifications, skills, etc.).
2. Break the roadmap into phases (Foundation, Building, Advanced, Revision).
3. Break phases into weekly plans. The plan must contain EXACTLY {total_weeks} weeks in total.
4. Each week has 3-7 concrete tasks specific to the goal (name actual topics, not generic advice).
5. Consider the user's current level and available study time.
6. Include mock tests, practice sessions, and review cycles where relevant.
7. Do NOT ask follow-up questions - infer what you can.

Return ONLY valid JSON matching:
{{"phases": [{{"title": str, "weeks": [{{"week_number": int, "title": str, "description": str, "tasks": [{{"task_text": str, "category": "study"|"practice"|"project"|"review"|"mock_test", "time_estimate": int}}]}}]}}]}}"""

    user_prompt = f"""Goal:
{goal}

User Profile:
{json.dumps(all_answers, indent=2)}

Generate the {total_weeks}-week preparation roadmap."""

    result = await _call_ai(system_prompt, user_prompt, db, 8192)
    phases = _normalize_phases(result) if isinstance(result, dict) else []
    if phases:
        return {"phases": _fit_to_weeks(phases, total_weeks)}, True

    logger.info("Using fallback roadmap for goal: %s", goal)
    return _get_fallback_roadmap(total_weeks), False
