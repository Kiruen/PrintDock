"""Bounded, indexed read models. Keep large result sets inside the database."""

from sqlalchemy import Integer, case, cast, func, select

from .tables import events, samples


def bounds(value: int, maximum: int, key: str):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{key} must be between 1 and {maximum}")


def history(conn, printer_id, since, now, limit):
    bounds(limit, 2000, "limit")
    c = samples.c
    filters = [c.printer_id == printer_id, c.ts.between(since, now)]
    points = select(c.ts).where(*filters).order_by(c.ts.desc()).limit(limit + 1)
    stamps = conn.scalars(points).all()
    if not stamps:
        return []
    if len(stamps) > limit:
        first = conn.scalar(select(func.min(c.ts)).where(*filters))
        last = stamps[0]
        # Keep the first point and the last point in each time bucket.
        stamps = [last]
        if limit >= 2:
            bucket = cast((c.ts - first) * (limit - 1) / (last - first + 1), Integer)
            buckets = select(func.max(c.ts)).where(*filters, c.ts > first).group_by(bucket)
            stamps = [first, *sorted(conn.scalars(buckets))[-(limit - 1) :]]
    query = select(samples).where(c.printer_id == printer_id, c.ts.in_(stamps)).order_by(c.ts)
    result = []
    for row in conn.execute(query).mappings():
        point = dict(row)
        for private in ("printer_id", "duration", "outcome"):
            del point[private]
        value = point["wifi_dbm"]
        point["wifi_signal"] = f"{value}dBm" if value is not None else None
        result.append(point)
    return result


def stats(conn, printer_id, hours, now):
    c = samples.c
    since = now - 3600 * hours

    def total(condition, amount=1):
        return func.coalesce(func.sum(case((condition, amount), else_=0)), 0)

    query = select(
        func.count().label("samples"),
        total(c.online, c.duration).label("online"),
        total(c.gcode_state == "RUNNING", c.duration).label("printing"),
        total(c.gcode_state == "PAUSE", c.duration).label("paused"),
        total(c.outcome == "completed").label("completed"),
        total(c.outcome == "failed").label("failed"),
        func.max(c.bed_temper).label("max_bed_temp"),
        func.max(c.nozzle_temper).label("max_nozzle_temp"),
        func.avg(c.wifi_dbm).label("avg_wifi_dbm"),
    ).where(c.printer_id == printer_id, c.ts.between(since, now))
    row = conn.execute(query).mappings().one()
    alerts = (
        select(func.count())
        .select_from(events)
        .where(
            events.c.printer_id == printer_id,
            events.c.ts.between(since, now),
            events.c.level.in_(["warning", "error"]),
        )
    )
    result = {"hours": hours, "alerts": conn.scalar(alerts)}
    for key in ("online", "printing", "paused"):
        result[key + "_minutes"] = round(float(row[key]) / 60, 2)
    for key in ("samples", "completed", "failed"):
        result[key] = int(row[key])
    for key in ("max_bed_temp", "max_nozzle_temp", "avg_wifi_dbm"):
        result[key] = round(float(row[key]), 2) if row[key] is not None else None
    result["utilization_pct"] = (
        round(100 * float(row["printing"]) / float(row["online"]), 1) if row["online"] else None
    )
    return result
