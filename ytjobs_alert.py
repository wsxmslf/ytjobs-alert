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


# jobType sur ytjobs : 3 = Full-time (salaire annuel), 5 = Part-time (horaire), autre = par projet
PERIOD = {"3": "/ an · Temps plein", "5": "/ h · Temps partiel"}


def money(n):
    return f"${n:,}".replace(",", " ")


def salary_line(j):
    lo, hi = j.get("minSalary"), j.get("maxSalary")
    period = PERIOD.get(str(j.get("jobType")), "/ projet")
    if lo and hi and lo != hi:
        amount = f"{money(lo)}–{money(hi)}"
    elif lo or hi:
        amount = money(lo or hi)
    else:
        kind = {"3": "Temps plein", "5": "Temps partiel"}.get(str(j.get("jobType")), "Par projet")
        return f"💰 Budget non indiqué · {kind}"
    return f"💰 {amount} {period}"


def place_line(j):
    place = j.get("locationType") or ""
    country = (j.get("locationDetails") or {}).get("countryName") or j.get("location")
    if country:
        place += f" ({country})"
    return f"🌍 {place}" if place else ""


def channel_line(c):
    name = c.get("name", "")
    subs = c.get("abvSubscribers")
    if c.get("type") == 0 and subs and subs != "0":
        return f"📺 {name} · {subs} abonnés"
    return f"🏢 {name}" if name else ""


def publish(payload):
    payload["topic"] = NTFY_TOPIC
    req = urllib.request.Request(
        "https://ntfy.sh/",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    urllib.request.urlopen(req, timeout=30).read()


def notify(job):
    company = job.get("company") or {}
    url = f"https://ytjobs.co/job/{job['id']}"
    lines = [salary_line(job), place_line(job), channel_line(company)]
    actions = [{"action": "view", "label": "Voir l'offre", "url": url}]
    yt = company.get("ytLink") or ""
    if company.get("type") == 0 and yt.rstrip("/").split("/")[-1] not in ("", "channel"):
        actions.append({"action": "view", "label": "Chaîne YouTube", "url": yt})
    publish({
        "title": f"🎬 YT Jobs · {job['jobTitle']}",
        "message": "\n".join(l for l in lines if l),
        "click": url,
        "priority": 4,
        "actions": actions,
    })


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
        # envoie la dernière offre réelle, pour voir le format
        notify(fetch_jobs()[0])
    else:
        sys.exit(main())
