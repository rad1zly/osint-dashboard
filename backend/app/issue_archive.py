"""Register documented issues and import bounded samples from their event windows."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from datetime import datetime, timedelta
from pathlib import Path
from subprocess import TimeoutExpired

from .collector import WIB, CollectionQueryError, latest_posts_window, upsert_post
from .models import Issue, IssueReference, Post, get_session, init_db

CATALOG = Path(__file__).resolve().parents[1] / "archive_issues.json"


def load_catalog():
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def window_jobs(item: dict):
    start = datetime.fromisoformat(item["start"]).replace(tzinfo=WIB)
    end = datetime.fromisoformat(item["end"]).replace(tzinfo=WIB)
    if item.get("active"):
        while start < end:
            stop = min(start + timedelta(days=1), end)
            yield item, start, stop, "DESC"
            start = stop
    else:
        yield item, start, end, "ASC"
        yield item, start, end, "DESC"


def fetch_job(job):
    item, start, end, order = job
    for size in (80, 30):
        try:
            rows = latest_posts_window(item["query"], start, end, size=size, order=order)
            return item, start, end, rows, None
        except (CollectionQueryError, TimeoutError, TimeoutExpired):
            continue
        except Exception as error:
            return item, start, end, [], type(error).__name__
    return item, start, end, [], "Sumber tidak mengembalikan hasil yang dapat diproses"


def register_items(items: list[dict]) -> None:
    with get_session() as session:
        topics = {topic.name: topic for topic in session.query(Issue)}
        for item in items:
            topic = topics.get(item["name"])
            if topic is None:
                topic = Issue(name=item["name"], query=item["query"], active=int(item.get("active", False)))
                session.add(topic)
                session.flush()
            if session.get(IssueReference, topic.id) is None:
                session.add(IssueReference(
                    issue_id=topic.id, kind="archive", source_url=item["source"],
                    event_start=datetime.fromisoformat(item["start"]),
                    event_end=datetime.fromisoformat(item["end"]),
                    note=item.get("status") or "Sampel sekitar tanggal peristiwa dari Media Intelligence.",
                ))
        session.commit()


def store_sample(item: dict, start: datetime, end: datetime, rows: list[dict]) -> dict:
    with get_session() as session:
        topic = session.query(Issue).filter_by(name=item["name"]).one()
        inserted = overlaps = out_of_range = 0
        for rec in rows:
            try:
                created_ms = float(rec.get("createdAt"))
            except (ValueError, TypeError):
                out_of_range += 1
                continue
            if not start.timestamp() * 1000 <= created_ms < end.timestamp() * 1000:
                out_of_range += 1
                continue
            existing = session.get(Post, str(rec.get("id")))
            if existing is not None and existing.issue_id not in (None, topic.id):
                overlaps += 1
            else:
                inserted += upsert_post(session, rec, issue_id=topic.id)
        session.commit()
        return {"inserted": inserted, "other_issue": overlaps, "out_of_range": out_of_range}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue", action="append", help="Only import these exact catalog names.")
    parser.add_argument("--register-only", action="store_true")
    args = parser.parse_args()
    items = [item for item in load_catalog() if not args.issue or item["name"] in args.issue]
    if args.issue and len(items) != len(set(args.issue)):
        parser.error("Nama isu tidak ditemukan di katalog")
    init_db()
    register_items(items)
    if args.register_only:
        return
    jobs = [job for item in items for job in window_jobs(item)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(fetch_job, job) for job in jobs]
        for task in as_completed(tasks):
            item, start, end, rows, error = task.result()
            stats = store_sample(item, start, end, rows) if rows else {}
            print(json.dumps({"issue": item["name"], "from": start.isoformat(),
                              "to": end.isoformat(), "received": len(rows), "error": error, **stats},
                             ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
