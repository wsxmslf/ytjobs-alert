"""Alerte YT Jobs : notifie sur le téléphone (via ntfy) chaque nouvelle offre Video Editor.

Source : https://ytjobs.co/job/search?role=video-editor
(API publique utilisée par le site : functionalArea=1 = Video Editor)
"""
import json
import os
import pathlib
import sys
import urllib.request

# Sujet ntfy : fourni par le secret GitHub NTFY_TOPIC (jamais écrit dans le code)
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
API = "https://app.ytjobs.co/api/jobs?limit=30&page=1&search=&filter%5BfunctionalArea%5D=1"
HERE = pathlib.Path(__file__).resolve().parent
STATE = HERE / "seen_ids.json"
LOG = HERE / "log.txt"
UA = {"User-Agent": "Mozilla/5.0 (job-alert)", "Accept": "application/json"}


def log(msg):
    from datetime import datetime
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M} {msg}\n")


def fetch_jobs():
    req = urllib.request.Request(API, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["data"]


def salary(j):
    lo, hi = j.get("minSalary"), j.get("maxSalary")
    if lo and hi:
        return f"${lo}-${hi}"
    return ""


def notify(job):
    company = (job.get("company") or {}).get("name", "")
    url = f"https://ytjobs.co/job/{job['id']}"
    parts = [company, salary(job), job.get("locationType") or ""]
    body = " · ".join(p for p in parts if p)
    req = urllib.request.Request(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=body.encode("utf-8"),
        headers={
            "Title": ("Nouvelle offre : " + job["jobTitle"]).encode("utf-8"),
            "Click": url,
            "Tags": "clapper",
        },
        method="POST",
    )
    urllib.request.urlopen(req, timeout=30).read()


def main():
    if not NTFY_TOPIC:
        log("erreur: variable NTFY_TOPIC absente")
        return 1
    try:
        jobs = fetch_jobs()
    except Exception as e:
        log(f"erreur API: {e}")
        return 1
    first_run = not STATE.exists()
    seen = set() if first_run else set(json.loads(STATE.read_text()))
    new = [j for j in jobs if str(j["id"]) not in seen]
    if first_run:
        log(f"initialisation: {len(jobs)} offres existantes mémorisées (pas de notif)")
    else:
        for j in reversed(new):
            try:
                notify(j)
                log(f"notif: {j['id']} {j['jobTitle']}")
            except Exception as e:
                log(f"erreur ntfy {j['id']}: {e}")
                continue
    seen.update(str(j["id"]) for j in jobs)
    STATE.write_text(json.dumps(sorted(seen)))
    return 0


if __name__ == "__main__":
    if "--test" in sys.argv:
        notify({"id": "", "jobTitle": "TEST - l'alerte fonctionne", "company": {"name": "YT Jobs alert"}})
    else:
        sys.exit(main())
