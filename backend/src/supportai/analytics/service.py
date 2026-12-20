"""Support metrics for a workspace, computed in SQL from tickets, events and ratings.

Periods are the last N days up to now. Days are counted in the workspace's time zone.
Durations are elapsed (wall-clock) time, not business hours: simple to read and to check.
"Resolved" counts resolve events, so a ticket resolved, reopened and resolved again counts
twice; resolution times use tickets that are resolved now.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.analytics.schemas import AgentRow, CountOut, DayPoint, Duration, Overview
from supportai.orgs.models import Organization

ACTIVE = ["OPEN", "IN_PROGRESS", "WAITING_FOR_CUSTOMER"]  # bound as :active


def _duration(median: Any, p90: Any, count: Any) -> Duration:
    return Duration(
        median_minutes=round(float(median), 1) if median is not None else None,
        p90_minutes=round(float(p90), 1) if p90 is not None else None,
        count=int(count or 0),
    )


def _share(met: Any, measured: Any) -> float | None:
    return round(float(met) / float(measured), 4) if measured else None


async def _timezone(db: AsyncSession, org_id: uuid.UUID) -> str:
    org = await db.get(Organization, org_id)
    return str((org.settings or {}).get("timezone") or "UTC") if org else "UTC"


async def overview(db: AsyncSession, org_id: uuid.UUID, days: int) -> Overview:
    tz = await _timezone(db, org_id)
    now = datetime.now(UTC)
    since = now - timedelta(days=days)
    p = {"org": org_id, "since": since, "now": now, "tz": tz, "active": ACTIVE}

    totals = (
        await db.execute(
            text(
                """
                SELECT
                  count(*) FILTER (WHERE created_at >= :since),
                  (SELECT count(*) FROM ticket_events WHERE org_id = :org AND created_at >= :since
                     AND type = 'status_changed' AND data->>'to' = 'RESOLVED'),
                  count(*) FILTER (WHERE status::text = ANY(:active)),
                  count(*) FILTER (WHERE status::text = ANY(:active) AND assignee_id IS NULL)
                FROM tickets WHERE org_id = :org
                """
            ),
            p,
        )
    ).one()
    reopened = await db.scalar(
        text(
            "SELECT count(*) FROM ticket_events WHERE org_id = :org AND created_at >= :since "
            "AND type = 'status_changed' AND data->>'reason' = 'reopened'"
        ),
        p,
    )
    frt = (
        await db.execute(
            text(
                """
                WITH d AS (
                  SELECT extract(epoch FROM first_responded_at - created_at) / 60 AS m
                  FROM tickets
                  WHERE org_id = :org AND created_at >= :since AND first_responded_at IS NOT NULL
                )
                SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY m),
                       percentile_cont(0.9) WITHIN GROUP (ORDER BY m), count(*) FROM d
                """
            ),
            p,
        )
    ).one()
    resolution = (
        await db.execute(
            text(
                """
                WITH d AS (
                  SELECT extract(epoch FROM resolved_at - created_at) / 60 AS m
                  FROM tickets WHERE org_id = :org AND resolved_at >= :since
                )
                SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY m),
                       percentile_cont(0.9) WITHIN GROUP (ORDER BY m), count(*) FROM d
                """
            ),
            p,
        )
    ).one()
    # A target counts once it can no longer change: met (answered/resolved in time) or missed.
    sla = (
        await db.execute(
            text(
                """
                SELECT
                  count(*) FILTER (WHERE first_response_due_at IS NOT NULL
                                   AND (first_responded_at IS NOT NULL
                                        OR first_response_breached_at IS NOT NULL)),
                  count(*) FILTER (WHERE first_response_due_at IS NOT NULL
                                   AND first_responded_at IS NOT NULL
                                   AND first_response_breached_at IS NULL),
                  count(*) FILTER (WHERE resolution_due_at IS NOT NULL
                                   AND (resolved_at IS NOT NULL
                                        OR resolution_breached_at IS NOT NULL)),
                  count(*) FILTER (WHERE resolution_due_at IS NOT NULL
                                   AND resolved_at IS NOT NULL
                                   AND resolution_breached_at IS NULL)
                FROM tickets WHERE org_id = :org AND created_at >= :since
                """
            ),
            p,
        )
    ).one()
    csat = (
        await db.execute(
            text(
                "SELECT avg(score), count(*) FROM csat_ratings "
                "WHERE org_id = :org AND created_at >= :since"
            ),
            p,
        )
    ).one()
    distribution = {
        int(score): int(n)
        for score, n in (
            await db.execute(
                text(
                    "SELECT score, count(*) FROM csat_ratings "
                    "WHERE org_id = :org AND created_at >= :since GROUP BY score"
                ),
                p,
            )
        ).all()
    }
    by_day = [
        DayPoint(day=d, created=int(c), resolved=int(r))
        for d, c, r in (
            await db.execute(
                text(
                    """
                    WITH days AS (
                      SELECT generate_series(
                        (:since AT TIME ZONE :tz)::date, (:now AT TIME ZONE :tz)::date,
                        interval '1 day')::date AS day
                    )
                    SELECT days.day,
                      (SELECT count(*) FROM tickets t WHERE t.org_id = :org
                         AND t.created_at >= :since
                         AND (t.created_at AT TIME ZONE :tz)::date = days.day),
                      (SELECT count(*) FROM ticket_events e WHERE e.org_id = :org
                         AND e.created_at >= :since
                         AND e.type = 'status_changed' AND e.data->>'to' = 'RESOLVED'
                         AND (e.created_at AT TIME ZONE :tz)::date = days.day)
                    FROM days ORDER BY days.day
                    """
                ),
                p,
            )
        ).all()
    ]

    async def counts(query: str) -> list[CountOut]:
        rows = await db.execute(text(query), p)
        return [CountOut(key=k, count=int(n)) for k, n in rows.all()]

    agents = [
        AgentRow(
            membership_id=mid,
            name=name,
            open_now=int(open_now),
            resolved=int(resolved),
            first_response=_duration(f50, f90, fn),
            csat_average=round(float(cavg), 2) if cavg is not None else None,
            csat_count=int(cn),
        )
        for mid, name, open_now, resolved, f50, f90, fn, cavg, cn in (
            await db.execute(
                text(
                    """
                    SELECT m.id, u.name,
                      (SELECT count(*) FROM tickets t WHERE t.org_id = :org
                         AND t.assignee_id = m.id AND t.status::text = ANY(:active)),
                      (SELECT count(*) FROM ticket_events e WHERE e.org_id = :org
                         AND e.actor_type = 'AGENT' AND e.actor_id = m.id
                         AND e.created_at >= :since
                         AND e.type = 'status_changed' AND e.data->>'to' = 'RESOLVED'),
                      f.p50, f.p90, coalesce(f.n, 0), c.avg, coalesce(c.n, 0)
                    FROM memberships m
                    JOIN users u ON u.id = m.user_id
                    LEFT JOIN LATERAL (
                      SELECT
                        percentile_cont(0.5) WITHIN GROUP (
                          ORDER BY extract(epoch FROM t.first_responded_at - t.created_at) / 60
                        ) AS p50,
                        percentile_cont(0.9) WITHIN GROUP (
                          ORDER BY extract(epoch FROM t.first_responded_at - t.created_at) / 60
                        ) AS p90,
                        count(*) AS n
                      FROM tickets t
                      WHERE t.org_id = :org AND t.assignee_id = m.id
                        AND t.created_at >= :since AND t.first_responded_at IS NOT NULL
                    ) f ON true
                    LEFT JOIN LATERAL (
                      SELECT avg(r.score) AS avg, count(*) AS n
                      FROM csat_ratings r JOIN tickets t ON t.id = r.ticket_id
                      WHERE r.org_id = :org AND t.assignee_id = m.id AND r.created_at >= :since
                    ) c ON true
                    WHERE m.org_id = :org AND m.status = 'ACTIVE'
                    ORDER BY 4 DESC, u.name
                    """
                ),
                p,
            )
        ).all()
    ]

    resolved = int(totals[1] or 0)
    return Overview(
        days=days,
        timezone=tz,
        created=int(totals[0] or 0),
        resolved=resolved,
        open_now=int(totals[2] or 0),
        unassigned_now=int(totals[3] or 0),
        reopened=int(reopened or 0),
        first_response=_duration(*frt),
        resolution=_duration(*resolution),
        sla_first_response_met=_share(sla[1], sla[0]),
        sla_first_response_measured=int(sla[0] or 0),
        sla_resolution_met=_share(sla[3], sla[2]),
        sla_resolution_measured=int(sla[2] or 0),
        csat_average=round(float(csat[0]), 2) if csat[0] is not None else None,
        csat_count=int(csat[1] or 0),
        csat_response_rate=_share(csat[1], resolved),
        csat_distribution={s: distribution.get(s, 0) for s in range(1, 6)},
        by_day=by_day,
        by_channel=await counts(
            "SELECT channel::text, count(*) FROM tickets "
            "WHERE org_id = :org AND created_at >= :since GROUP BY 1 ORDER BY 2 DESC"
        ),
        by_priority=await counts(
            "SELECT priority::text, count(*) FROM tickets "
            "WHERE org_id = :org AND created_at >= :since GROUP BY 1 ORDER BY 2 DESC"
        ),
        agents=agents,
    )


CSV_COLUMNS = [
    "number",
    "subject",
    "status",
    "priority",
    "channel",
    "customer_email",
    "assignee",
    "created_at",
    "first_responded_at",
    "resolved_at",
    "first_response_minutes",
    "resolution_minutes",
    "first_response_sla_missed",
    "resolution_sla_missed",
    "csat_score",
    "tags",
]


def _safe(value: Any) -> Any:
    # Spreadsheet apps run cells starting with = + - @ as formulas: neutralize them.
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


async def tickets_csv(db: AsyncSession, org_id: uuid.UUID, days: int) -> tuple[str, int]:
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (
        await db.execute(
            text(
                """
                SELECT t.number, t.subject, t.status::text, t.priority::text, t.channel::text,
                  c.email, u.name, t.created_at, t.first_responded_at, t.resolved_at,
                  round((extract(epoch FROM t.first_responded_at - t.created_at) / 60)::numeric, 1),
                  round((extract(epoch FROM t.resolved_at - t.created_at) / 60)::numeric, 1),
                  t.first_response_breached_at IS NOT NULL,
                  t.resolution_breached_at IS NOT NULL,
                  r.score,
                  coalesce((SELECT string_agg(g.name, ' ' ORDER BY g.name)
                            FROM ticket_tags tt JOIN tags g ON g.id = tt.tag_id
                            WHERE tt.ticket_id = t.id), '')
                FROM tickets t
                JOIN customers c ON c.id = t.customer_id
                LEFT JOIN memberships m ON m.id = t.assignee_id
                LEFT JOIN users u ON u.id = m.user_id
                LEFT JOIN csat_ratings r ON r.ticket_id = t.id
                WHERE t.org_id = :org AND t.created_at >= :since
                ORDER BY t.number
                """
            ),
            {"org": org_id, "since": since},
        )
    ).all()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                _safe(v.isoformat() if isinstance(v, datetime) else v) if v is not None else ""
                for v in row
            ]
        )
    return out.getvalue(), len(rows)
