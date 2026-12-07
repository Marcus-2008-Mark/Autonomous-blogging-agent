from collections import Counter
from datetime import datetime, timedelta


def _parse_timestamp(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None


def _failure_category(run):
    message = (run.get("message") or "").casefold()
    if "source" in message or "news" in message:
        return "source availability"
    if "writer" in message or "article generation" in message or "ai" in message:
        return "article generation"
    if "blogger" in message or "publish" in message or "oauth" in message:
        return "Blogger publishing"
    if "topic" in message or "trend" in message:
        return "sports topic discovery"
    return "pipeline reliability"


def build_editorial_report(runs, published_total, daily_target, now):
    cutoff = now - timedelta(days=30)
    recent_runs = []
    for run in runs:
        timestamp = _parse_timestamp(run.get("started_at") or run.get("scheduled_for"))
        if timestamp is None:
            continue
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=now.tzinfo)
        if timestamp >= cutoff:
            recent_runs.append(run)

    published_runs = [run for run in recent_runs if run.get("status") == "published"]
    failed_runs = [
        run for run in recent_runs
        if run.get("status") in {"failed", "uncertain"}
    ]
    terminal_runs = [
        run for run in recent_runs
        if run.get("status") in {"published", "failed", "uncertain"}
    ]

    denominator = len(terminal_runs)
    success_rate = (
        round(100 * len(published_runs) / denominator) if denominator else None
    )
    failure_categories = Counter(_failure_category(run) for run in failed_runs)
    slot_outcomes = {}
    for run in terminal_runs:
        scheduled = _parse_timestamp(run.get("scheduled_for"))
        slot = scheduled.strftime("%H:%M") if scheduled else "unknown"
        outcome = slot_outcomes.setdefault(slot, {"published": 0, "failed": 0})
        outcome["published" if run["status"] == "published" else "failed"] += 1

    recommendations = []
    if not terminal_runs:
        recommendations.append(
            {
                "priority": "info",
                "title": "Collect a baseline",
                "detail": (
                    "No completed runs are available in the last 30 days yet. "
                    "The agent will learn from actual sports publishing outcomes "
                    "before making performance claims."
                ),
                "evidence": "0 completed runs in the last 30 days",
            }
        )
    else:
        if failure_categories:
            category, count = failure_categories.most_common(1)[0]
            if count >= 2 or len(failed_runs) >= 3:
                recommendations.append(
                    {
                        "priority": "high" if count >= 3 else "medium",
                        "title": f"Investigate {category}",
                        "detail": (
                            "This is the most common recent failure pattern. "
                            "Check the run details and provider status before "
                            "changing the schedule."
                        ),
                        "evidence": f"{count} of {len(failed_runs)} unsuccessful runs",
                    }
                )
        if len(terminal_runs) >= 6 and success_rate is not None and success_rate < 70:
            recommendations.append(
                {
                    "priority": "high",
                    "title": "Review the daily publishing target",
                    "detail": (
                        "Recent runs are completing below a 70% publish rate. "
                        "Consider checking trend quality and source coverage before "
                        "adding more publishing slots."
                    ),
                    "evidence": f"{success_rate}% success across {denominator} completed runs",
                }
            )
        low_volume_slots = [
            slot for slot, outcomes in slot_outcomes.items()
            if outcomes["failed"] >= 2 and outcomes["failed"] > outcomes["published"]
        ]
        if low_volume_slots:
            recommendations.append(
                {
                    "priority": "medium",
                    "title": "Review underperforming time slots",
                    "detail": (
                        "These slots have more unsuccessful than successful runs. "
                        "Check whether current sports coverage is available at "
                        "those times."
                    ),
                    "evidence": ", ".join(sorted(low_volume_slots)),
                }
            )
        if not recommendations:
            recommendations.append(
                {
                    "priority": "positive",
                    "title": "Keep monitoring the current cadence",
                    "detail": (
                        "No repeated operational issue is evident in the recent "
                        "history. Continue collecting results before making "
                        "schedule changes."
                    ),
                    "evidence": (
                        f"{len(published_runs)} published, {len(failed_runs)} "
                        "unsuccessful runs in the last 30 days"
                    ),
                }
            )

    return {
        "label": "Editorial operations agent",
        "mode": "rules-based learning from saved run history",
        "window_days": 30,
        "sample_size": len(recent_runs),
        "completed_runs": denominator,
        "published_runs": len(published_runs),
        "failed_runs": len(failed_runs),
        "success_rate": success_rate,
        "published_total": published_total,
        "daily_target": daily_target,
        "top_failure_patterns": [
            {"category": category, "count": count}
            for category, count in failure_categories.most_common(3)
        ],
        "recommendations": recommendations[:4],
        "generated_at": now.isoformat(),
    }
