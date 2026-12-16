"""Alerte offres de montage vidéo en remote : notifie le téléphone (via ntfy) à chaque nouvelle offre.

Sources :
  🎬 YT Jobs        https://ytjobs.co/job/search?role=video-editor   (API publique)
  🎥 ProductionHUB  https://www.productionhub.com/jobs               (flux RSS public)
  🌐 Remote OK      https://remoteok.com/remote-video-jobs           (API publique)
  🎞️ videoeditor.jobs https://videoeditor.jobs/                       (page d'accueil, 100 % remote)
  🟠 Reddit         r/forhire, r/HireAnEditor, r/VideoEditorsForHire + recherche
                    (actif seulement si REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET sont fournis)
  🇫🇷 France Travail API offres d'emploi v2
                    (actif seulement si FT_CLIENT_ID / FT_CLIENT_SECRET sont fournis)

Les secrets (sujet ntfy, clés) viennent des variables d'environnement, jamais du code.
"""
import base64
import html
import json
import os
import pathlib
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
HERE = pathlib.Path(__file__).resolve().parent
STATE = HERE / "seen_ids.json"
LOG = HERE / "log.txt"
UA = "Mozilla/5.0 (compatible; job-alert/2.0)"
DRY_RUN = "--dry-run" in sys.argv  # affiche ce qui serait envoyé, sans notifier

# ---------------------------------------------------------------- filtres communs

# Le poste doit être du montage vidéo
EDITING = re.compile(
    r"video\s*-?\s*edit|\beditor\b|\bediting\b|\bmonteur|\bmonteuse|\bmontage\b|"
    r"post[\s-]?prod|short[\s-]?form edit|youtube edit|\bcutter\b",
    re.I,
)
# ... mais pas un autre type d'"editor"
NOT_EDITING = re.compile(
    r"\b(copy|photo|text|book|manuscript|content writer|line|developmental|wiki|"
    r"newsletter|blog|article|technical|magazine|managing|news)\s*-?\s*editor\b|"
    r"\beditor[\s-]+in[\s-]+chief\b",
    re.I,
)
# Signes d'un poste sur place
ONSITE = re.compile(
    r"\bon[\s-]?site\b|\bin[\s-]?person\b|\bin[\s-]?office\b|must (be )?(located|based|live) in|"
    r"\blocal (to|candidates|only)\b|\bnot remote\b|\bno remote\b|\bsur place\b",
    re.I,
)
# Poste qui demande de tourner / se déplacer : pas du montage 100 % à distance
SHOOTING_TITLE = re.compile(
    r"videograph|camera|shooter|photograph|content creator|director of photography|\bDP\b|"
    r"cadreur|cam[ée]raman|vid[ée]aste|r[ée]alisateur",
    re.I,
)
SHOOTING_TEXT = re.compile(
    r"\btravel\b|\bon[\s-]?location\b|\bcapture\b|\bshoot(s|ing)?\b|\bfilm(ing)? (on|at|in)\b|"
    r"\bcamera operat|\bvideograph|\bon set\b|\bd[ée]placements?\b|\btournages?\b",
    re.I,
)


def remote_editing_only(title, text):
    """Vrai seulement si rien n'indique du tournage, des déplacements ou du sur place."""
    return not (SHOOTING_TITLE.search(title) or SHOOTING_TEXT.search(text) or ONSITE.search(f"{title} {text}"))


MONEY = re.compile(
    r"(?:[$€£]\s?\d[\d,.\s]*k?|\d[\d,.]*\s?(?:k\s?)?(?:usd|eur|€|\$|dollars?|euros?))"
    r"(?:\s?(?:-|–|to|à)\s?[$€£]?\s?\d[\d,.]*k?\s?(?:usd|eur|€)?)?"
    r"(?:\s?(?:/|per|par|an|a)\s?(?:hr|hour|heure|h|video|vid|vidéo|project|projet|min(?:ute)?|month|mois|week|semaine|year|an)\b)?",
    re.I,
)


def is_editing(text, title=""):
    t = f"{title} {text}"
    return bool(EDITING.search(title or text)) and not NOT_EDITING.search(title or t)


def budget_from_text(text):
    m = MONEY.search(text or "")
    return f"💰 {m.group(0).strip()} (lu dans l'annonce)" if m else "💰 Budget non indiqué"


def clean(text, n=None):
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:n] + "…" if n and len(text) > n else text


# ---------------------------------------------------------------- utilitaires

def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M} {msg}"
    print(line)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def http(url, headers=None, data=None, method=None):
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def publish(payload):
    if DRY_RUN:
        print("---\n" + payload["title"] + "\n" + payload["message"] + "\n" + payload["click"])
        return
    payload["topic"] = NTFY_TOPIC
    http("https://ntfy.sh/", {"Content-Type": "application/json"},
         json.dumps(payload).encode("utf-8"), "POST")


def notif(title, lines, url, priority=3, extra_actions=()):
    actions = [{"action": "view", "label": "Voir l'offre", "url": url}, *extra_actions]
    return {"title": title, "message": "\n".join(l for l in lines if l),
            "click": url, "priority": priority, "actions": actions}


# ---------------------------------------------------------------- 🎬 YT Jobs

YT_API = "https://app.ytjobs.co/api/jobs?limit=30&page=1&search=&filter%5BfunctionalArea%5D=1"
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


def ytjobs_payload(j):
    c = j.get("company") or {}
    url = f"https://ytjobs.co/job/{j['id']}"
    extra = []
    yt = c.get("ytLink") or ""
    if c.get("type") == 0 and yt.rstrip("/").split("/")[-1] not in ("", "channel"):
        extra.append({"action": "view", "label": "Chaîne YouTube", "url": yt})
    return notif(f"🎬 YT Jobs · {j['jobTitle']}",
                 [salary_line(j), place_line(j), channel_line(c)], url, 4, extra)


def src_ytjobs():
    # Toutes les offres de cette catégorie sont du montage ; on ne garde que le 100 % Remote
    # (pas Hybrid / Onsite).
    for j in json.loads(http(YT_API))["data"]:
        remote = (j.get("locationType") or "").lower() == "remote"
        yield str(j["id"]), (ytjobs_payload(j) if remote else None)  # clé sans préfixe (compatibilité)


# ---------------------------------------------------------------- 🎥 ProductionHUB

def src_productionhub():
    xml = http("https://www.productionhub.com/jobs/rss", {"Accept": "application/rss+xml"})
    for it in re.findall(r"<item>(.*?)</item>", xml, re.S):
        get = lambda tag: html.unescape((re.search(rf"<{tag}>(.*?)</{tag}>", it, re.S) or [None, ""])[1])
        link, title, cat, desc = get("link"), get("title"), get("category"), get("description")
        key = "ph:" + (re.search(r"/job/(\d+)", link) or [None, link])[1]
        text = f"{title} {cat} {desc}"
        # Le flux ne donne pas le lieu : on exige que l'annonce dise "remote" et rien de "sur place"
        ok = is_editing(desc, title) and re.search(r"\bremote\b|\bwork from home\b|\bWFH\b", text, re.I) \
            and remote_editing_only(title, f"{cat} {desc}")
        yield key, (notif(f"🎥 ProductionHUB · {clean(title)}",
                          [budget_from_text(desc), "🌍 Remote (mentionné dans l'annonce)",
                           f"🗂️ {clean(cat)}"], link) if ok else None)


# ---------------------------------------------------------------- 🌐 Remote OK

def src_remoteok():
    data = json.loads(http("https://remoteok.com/api"))[1:]  # [0] = mentions légales
    for j in data:
        title = clean(j.get("position", ""))
        desc = clean(j.get("description", ""))
        ok = is_editing(desc, title) and remote_editing_only(title, desc)
        lo, hi = j.get("salary_min") or 0, j.get("salary_max") or 0
        pay = f"💰 {money(lo)}–{money(hi)} / an" if lo and hi else "💰 Budget non indiqué"
        loc = j.get("location") or "partout"
        yield f"rok:{j['id']}", (notif(f"🌐 Remote OK · {title}",
                                       [pay, f"🌍 Remote · {clean(loc)}", f"🏢 {clean(j.get('company',''))}"],
                                       j.get("url") or j.get("apply_url")) if ok else None)


# ---------------------------------------------------------------- 🟠 Reddit

REDDIT_SUBS = ["forhire", "HireAnEditor", "VideoEditorsForHire"]
REDDIT_SEARCH = 'title:hiring ("video editor" OR "youtube editor" OR "short form editor" OR "editor needed")'
HIRING = re.compile(r"\[\s*hiring\s*\]|\bhiring\b|\blooking for (an? )?(video )?editor|\beditor (wanted|needed)\b", re.I)
FOR_HIRE = re.compile(
    r"\[\s*for\s*hire\s*\]|\bfor hire\b|\bhire me\b|\bavailable for\b|\bopen for (work|commissions?)\b|"
    r"\blooking for (work|clients|gigs|projects|jobs?|opportunit)|\bmy (services|portfolio|rates)\b|"
    r"\bi('m| am) (a|an) (video )?editor\b|\boffering\b|\b\[offer\]",
    re.I,
)


def reddit_token():
    cid, sec = os.environ.get("REDDIT_CLIENT_ID"), os.environ.get("REDDIT_CLIENT_SECRET")
    if not (cid and sec):
        return None
    auth = base64.b64encode(f"{cid}:{sec}".encode()).decode()
    body = http("https://www.reddit.com/api/v1/access_token",
                {"Authorization": f"Basic {auth}", "User-Agent": "script:job-alert:v2.0"},
                b"grant_type=client_credentials", "POST")
    return json.loads(body)["access_token"]


def src_reddit():
    token = reddit_token()
    if not token:
        return  # pas de clés Reddit : source désactivée
    h = {"Authorization": f"bearer {token}", "User-Agent": "script:job-alert:v2.0"}
    urls = [f"https://oauth.reddit.com/r/{'+'.join(REDDIT_SUBS)}/new?limit=50",
            "https://oauth.reddit.com/search?sort=new&t=week&limit=50&q=" + urllib.parse.quote(REDDIT_SEARCH)]
    for url in urls:
        for c in json.loads(http(url, h))["data"]["children"]:
            p = c["data"]
            title, body = p.get("title", ""), p.get("selftext", "")
            flair = p.get("link_flair_text") or ""
            head = f"{flair} {title}"
            recruiting = (HIRING.search(head) and not FOR_HIRE.search(head)   # quelqu'un qui recrute
                          and not FOR_HIRE.search(body[:300]))                # pas un monteur qui se vend
            editing = EDITING.search(f"{title} {body}") and not NOT_EDITING.search(title)
            # Sur Reddit, le créateur filme souvent lui-même ("I shoot, you edit") : on ne juge
            # le tournage que sur le titre, et on exclut tout ce qui est sur place.
            ok = (recruiting and editing and not SHOOTING_TITLE.search(title)
                  and not ONSITE.search(f"{title} {body}") and not p.get("over_18"))
            link = "https://www.reddit.com" + p["permalink"]
            yield f"rd:{p['id']}", (notif(f"🟠 Reddit r/{p['subreddit']} · {clean(title, 120)}",
                                          [budget_from_text(f"{title} {body}"),
                                           f"👤 u/{p.get('author')}"], link, 4) if ok else None)


# ---------------------------------------------------------------- 🇫🇷 France Travail

FT_REMOTE = re.compile(
    r"100\s?%\s?(en\s)?t[ée]l[ée]travail|t[ée]l[ée]travail\s(total|complet|int[ée]gral|à 100)|"
    r"full[\s-]?remote|100\s?%\s?remote|enti[èe]rement (à|a) distance|full t[ée]l[ée]travail",
    re.I,
)


def src_francetravail():
    cid, sec = os.environ.get("FT_CLIENT_ID"), os.environ.get("FT_CLIENT_SECRET")
    if not (cid and sec):
        return  # pas de clés France Travail : source désactivée
    tok = json.loads(http(
        "https://entreprise.francetravail.fr/connexion/oauth2/access_token?realm=%2Fpartenaire",
        {"Content-Type": "application/x-www-form-urlencoded"},
        urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid,
                                "client_secret": sec, "scope": "api_offresdemploiv2 o2dsoffre"}).encode(),
        "POST"))["access_token"]
    for mots in ("monteur vidéo", "video editor", "monteur truquiste"):
        q = urllib.parse.urlencode({"motsCles": mots, "range": "0-49", "sort": "1"})
        body = http(f"https://api.francetravail.io/partenaire/offresdemploi/v2/offres/search?{q}",
                    {"Authorization": f"Bearer {tok}"})
        for o in (json.loads(body) if body.strip() else {}).get("resultats", []):
            title, desc = o.get("intitule", ""), o.get("description", "")
            ok = (is_editing(desc, title) and FT_REMOTE.search(f"{title} {desc}")
                  and remote_editing_only(title, desc))
            url = f"https://candidat.francetravail.fr/offres/recherche/detail/{o['id']}"
            sal = (o.get("salaire") or {}).get("libelle")
            yield f"ft:{o['id']}", (notif(f"🇫🇷 France Travail · {clean(title)}",
                                          [f"💰 {sal}" if sal else "💰 Salaire non indiqué",
                                           f"🌍 Télétravail complet · {(o.get('lieuTravail') or {}).get('libelle', '')}",
                                           f"📄 {o.get('typeContratLibelle', '')} · {(o.get('entreprise') or {}).get('nom', '')}"],
                                          url) if ok else None)


# ---------------------------------------------------------------- 🎞️ videoeditor.jobs

VEJ_ROW = re.compile(
    r'<a href="(/jobs/[^"]+)"[^>]*class="t"[^>]*>(.*?)</a>.*?'
    r'<span class="cn">(.*?)</span>.*?'
    r'<div class="pay[^"]*">(.*?)</div>.*?'
    r'mode-chip m-([a-z-]+)".*?'
    r'<div class="where">(.*?)</div>',
    re.S,
)


def src_videoeditorjobs():
    page = http("https://videoeditor.jobs/", {"Accept": "text/html"})
    for row in page.split('class="g row')[1:]:
        m = VEJ_ROW.search(row[:4000])
        if not m:
            continue
        path, title, company, pay, mode, where = m.groups()
        title, company, pay = clean(title), clean(company), clean(pay)
        where = clean(re.sub(r'<span class="wt">.*?</span>', "", where))
        # Uniquement le 100 % remote, pas de tournage (UGC / drama IA gardés)
        ok = mode == "remote" and not SHOOTING_TITLE.search(title)
        url = "https://videoeditor.jobs" + path
        yield f"vej:{path.rsplit('/', 1)[-1]}", (notif(
            f"🎞️ videoeditor.jobs · {title}",
            [f"💰 {pay}" if pay and pay != "—" else "💰 Budget non indiqué",
             f"🌍 Remote · {where}" if where else "🌍 Remote",
             f"🏢 {company}" if company else ""], url, 4) if ok else None)


SOURCES = {"ytjobs": src_ytjobs, "ph": src_productionhub, "rok": src_remoteok,
           "rd": src_reddit, "ft": src_francetravail, "vej": src_videoeditorjobs}


# ---------------------------------------------------------------- boucle principale

def send_test(name):
    """Envoie une vraie notif de test avec la première offre retenue de la source, sans toucher à l'état."""
    for key, payload in SOURCES[name]() or []:
        if payload:
            payload["title"] = "🧪 TEST · " + payload["title"]
            publish(payload)
            log(f"[{name}] notif de test envoyée: {payload['title']}")
            return 0
    log(f"[{name}] test: aucune offre retenue")
    return 1


def main():
    test = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--test=")]
    if test:
        return send_test(test[0])
    if not NTFY_TOPIC and not DRY_RUN:
        log("erreur: variable NTFY_TOPIC absente")
        return 1
    seen = set(json.loads(STATE.read_text())) if STATE.exists() else set()
    if any(s.isdigit() for s in seen):
        seen.add("init:ytjobs")  # état créé par l'ancienne version
    only = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--only=")]
    for name, fn in SOURCES.items():
        if only and name not in only:
            continue
        first = f"init:{name}" not in seen and not DRY_RUN
        try:
            items = list(fn() or [])
        except Exception as e:
            log(f"[{name}] erreur source: {e}")
            continue
        if not items:
            continue
        sent = 0
        for key, payload in reversed(items):
            if key in seen and not DRY_RUN:
                continue
            seen.add(key)
            if payload is None or first:
                continue
            try:
                publish(payload)
                sent += 1
                log(f"[{name}] notif: {payload['title']}")
            except Exception as e:
                log(f"[{name}] erreur ntfy: {e}")
        if first:
            log(f"[{name}] initialisation: {len(items)} offres mémorisées (pas de notif)")
            seen.add(f"init:{name}")
    if not DRY_RUN:
        STATE.write_text(json.dumps(sorted(seen)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
