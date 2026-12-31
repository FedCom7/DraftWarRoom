"""Infortuni durante la partita, per i segni sul grafico "Quando hanno fatto i punti".

Due fonti:
- il testo delle giocate (nflverse per le giornate concluse, ESPN per quella in corso) dice quando un
  giocatore si fa male e quando rientra;
- le notizie ESPN sugli infortuni dicono "questionable to return" e "ruled out". Hanno l'ora vera: si
  traduce in minuto di gioco con l'ora delle giocate. ESPN tiene solo l'ultima notizia di ogni giocatore,
  quindi si conservano man mano in data/raw/espn_injnews_<giornata>.json.

Un segno è [secondi di gioco, tipo, testo]: inj infortunio, ret rientro annunciato, seen prima giocata
dopo l'infortunio senza annuncio, q in dubbio, out fuori. La stessa logica per il sito senza server
è in web/live.js: se cambi una regola, cambiala in tutte e due.
"""
import json, os, re
from collections import defaultdict
from datetime import datetime

TEXT = re.compile(r"\b([A-Z]{2,3})-(?:\d+-)?([A-Z][A-Za-z']*\.(?:(?:St\.|Van|De|La) )?[A-Za-z'\-]+(?: (?:Jr|Sr|II|III|IV)\b\.?)?)"
                  r" (was injured during|has returned to)")
TEAM = {"HST": "HOU", "CLV": "CLE", "BLT": "BAL", "ARZ": "ARI", "LA": "LAR", "WAS": "WSH", "JAC": "JAX"}
# chi ha avuto un ruolo in attacco (o nei calci) in quella giocata: serve a capire se è tornato in campo
ROLES = ("receiver", "passer", "rusher", "kicker", "scorer")
OUT = re.compile(r"ruled out|(?:won't|will not|not expected to) return|out for the (?:rest|remainder)", re.I)
QUE = re.compile(r"(?:questionable|doubtful) to return", re.I)


def news_kind(text):
    return "out" if OUT.search(text or "") else "q" if QUE.search(text or "") else None


def squeeze(name):
    return re.sub(r"[^a-z]", "", re.sub(r" (?:Jr|Sr|II|III|IV)\.?$", "", name).lower())


def marks_from(events, touches):
    """events [(sec, tipo)] in ordine, touches [sec]: aggiunge il rientro non annunciato."""
    out, hurt = [], None
    for sec, kind in sorted(events, key=lambda e: e[0]):
        if kind == "inj":
            if hurt is None or sec > hurt:
                out.append([sec, "inj"])
                hurt = sec
        elif hurt is not None:
            out.append([sec, "ret"])
            hurt = None
    done = []
    for i, (sec, kind) in enumerate(out):
        done.append([sec, kind])
        if kind != "inj":
            continue
        nxt = out[i + 1][0] if i + 1 < len(out) else 10 ** 9
        seen = min((t for t in touches if sec < t < nxt), default=None)
        if seen is not None:
            done.append([seen, "seen"])
    return done


def history(rows, num, season, raw, gsis_to_espn):
    """Giornate concluse, dal play-by-play nflverse: {id ESPN: {giornata: segni}}."""
    pbp = os.path.join(raw, "nflverse", f"pbp_{season}.csv.gz")
    wk = os.path.join(raw, "nflverse", f"stats_player_week_{season}.csv")
    if not (os.path.exists(pbp) and os.path.exists(wk)):
        return {}
    by_week, by_team = {}, {}
    for r in rows(wk):
        t = TEAM.get(r["team"], r["team"])
        by_week[(r["week"], t, squeeze(r["player_name"]))] = r["player_id"]
        by_team[(t, squeeze(r["player_name"]))] = r["player_id"]
    ev, touch = defaultdict(list), defaultdict(list)
    for r in rows(pbp):
        left = num(r, "game_seconds_remaining")
        if left is None:
            continue
        sec, week = int(max(0, 3600 - left)), str(int(num(r, "week") or 0))
        for k in ("receiver_player_id", "rusher_player_id", "passer_player_id", "kicker_player_id"):
            if r.get(k) in gsis_to_espn:
                touch[(r[k], week)].append(sec)
        for t, n, what in TEXT.findall(r.get("desc") or ""):
            t = TEAM.get(t, t)
            pid = by_week.get((week, t, squeeze(n))) or by_team.get((t, squeeze(n)))
            if pid in gsis_to_espn:
                ev[(pid, week)].append((sec, "inj" if what.startswith("was") else "ret"))
    out = defaultdict(dict)
    for (pid, week), e in ev.items():
        m = marks_from(e, touch.get((pid, week), []))
        if m:
            out[str(gsis_to_espn[pid])][week] = m
    return out


def _clock(pl):
    c = (pl.get("clock") or {}).get("value")
    if c is None:
        return None
    return int((((pl.get("period") or {}).get("number") or 1) - 1) * 900 + (900 - c))


def _ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def live(raw, week, event_ids):
    """Giornata in corso: eventi grezzi {hurt: [[squadra, nome, sec, tipo]], touch: {id: [sec]}, news: {id: segni}}.
    I nomi si abbinano ai giocatori nella pagina, che ha già l'elenco."""
    hurt, touch = [], defaultdict(set)
    for eid in sorted(event_ids):
        path = os.path.join(raw, "espn_plays", f"{eid}.json")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            items = json.load(f).get("items") or []
        for pl in items:
            sec = _clock(pl)
            if sec is None:
                continue
            for part in pl.get("participants") or []:
                m = re.search(r"/athletes/(\d+)", ((part.get("athlete") or {}).get("$ref") or ""))
                if m and part.get("type") in ROLES:
                    touch[m.group(1)].add(sec)
            for t, n, what in TEXT.findall(pl.get("text") or ""):
                hurt.append([TEAM.get(t, t), n, sec, "inj" if what.startswith("was") else "ret"])
    return {"hurt": hurt, "touch": {k: sorted(v) for k, v in touch.items()}, "news": saved_news(raw, week)}


def saved_news(raw, week):
    path = os.path.join(raw, f"espn_injnews_{week}.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_news(raw, week, feed, scoreboard):
    """Tiene le notizie uscite mentre la partita del giocatore era in corso, con il minuto di gioco."""
    walls = {}
    for e in scoreboard.get("events") or []:
        path = os.path.join(raw, "espn_plays", f"{e['id']}.json")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            w = sorted((_ts(p["wallclock"]), _clock(p)) for p in json.load(f).get("items") or []
                       if p.get("wallclock") and _clock(p) is not None)
        if w:
            for c in ((e.get("competitions") or [{}])[0].get("competitors") or []):
                walls[(c.get("team") or {}).get("id")] = w
    news = saved_news(raw, week)
    for team in feed.get("injuries") or []:
        w = walls.get(team.get("id"))
        if not w:
            continue
        for i in team.get("injuries") or []:
            text = i.get("shortComment") or ""
            kind = news_kind(text)
            m = re.search(r"/id/(\d+)", json.dumps((i.get("athlete") or {}).get("links") or []))
            if not (kind and m and i.get("date")):
                continue
            ts = _ts(i["date"])
            if ts < w[0][0] or ts > w[-1][0] + 900:      # prima o dopo la partita: non è un infortunio di gioco
                continue
            sec = next((s for t, s in w if t >= ts), w[-1][1])
            lst = news.setdefault(m.group(1), [])
            if not any(x[1] == kind and x[2] == text[:160] for x in lst):
                lst.append([sec, kind, text[:160]])
    with open(os.path.join(raw, f"espn_injnews_{week}.json"), "w", encoding="utf-8") as f:
        json.dump(news, f, ensure_ascii=False)
    return news


def add_news(hist, raw, week_now):
    """Aggiunge alle giornate concluse le notizie conservate."""
    for w in range(1, week_now):
        for pid, lst in saved_news(raw, w).items():
            cur = hist.setdefault(pid, {}).setdefault(str(w), [])
            cur.extend(lst)
            cur.sort(key=lambda m: m[0])
    return hist
