"""Infortuni durante la partita, per i segni sul grafico "Quando hanno fatto i punti".

Due fonti:
- il testo delle giocate (nflverse per le giornate concluse, ESPN per quella in corso) dice quando un
  giocatore si fa male e quando rientra;
- l'archivio notizie per giocatore di ESPN fantasy (Rotowire) dice "questionable to return", "ruled out",
  "returned", anche per le partite di mesi fa. Hanno l'ora vera: si traduce in minuto di gioco con l'ora
  delle giocate. Si legge per chi è passato da una rosa della lega e si conserva in data/raw.

Un segno è [secondi di gioco, tipo, testo]. Dalle giocate: inj infortunio, ret rientro, seen prima giocata
dopo. Dalle notizie: ninj, nq in dubbio, nret, nout fuori. Li fonde hurtMarks in web/parts/pI_js.html.
Le stesse regole per il sito senza server sono in web/live.js: se ne cambi una, cambiala in tutte e due.
"""
import json, os, re
from collections import defaultdict
from datetime import datetime

TEXT = re.compile(r"\b([A-Z]{2,3})-(?:\d+-)?([A-Z][A-Za-z']*\.(?:(?:St\.|Van|De|La) )?[A-Za-z'\-]+(?: (?:Jr|Sr|II|III|IV)\b\.?)?)"
                  r" (was injured during|has returned to)")
TEAM = {"HST": "HOU", "CLV": "CLE", "BLT": "BAL", "ARZ": "ARI", "LA": "LAR", "WAS": "WSH", "JAC": "JAX"}
# chi ha avuto un ruolo in attacco (o nei calci) in quella giocata: serve a capire se è tornato in campo
ROLES = ("receiver", "passer", "rusher", "kicker", "scorer")
OUT = re.compile(r"ruled out|downgraded to out|(?:won't|will not|not expected to) return|(?:out|done) for the (?:rest|remainder|day|game|night)", re.I)
QUE = re.compile(r"(?:questionable|doubtful|uncertain|probable) to return", re.I)


RET = re.compile(r"has returned|returned to|re-entered|checked back in|back in (?:the|\w+day's) game|cleared to return", re.I)
INJ = re.compile(r"locker room|medical tent|carted|exited|left \w+day|(?:being|was) evaluated|suffered|limped|helped off|shaken up|not on the field", re.I)
RECAP = re.compile(r"\b\d+-\d+ (?:\w+ )?(?:win|loss|tie|victory)")


def news_kind(text, name=""):
    """nout, nq, nret, ninj oppure None. I resoconti di fine partita e le notizie su altri non contano."""
    last = re.sub(r" (?:Jr|Sr|II|III|IV)\.?$", "", name).split(" ", 1)[-1]
    if RECAP.search(text) or last.lower() not in text[:70].lower():
        return None
    for k, rx in (("nout", OUT), ("nq", QUE), ("nret", RET), ("ninj", INJ)):
        if rx.search(text):
            return k
    return None


def squeeze(name):
    return re.sub(r"[^a-z]", "", re.sub(r" (?:Jr|Sr|II|III|IV)\.?$", "", name).lower())


def with_seen(marks, touches):
    """Ordina i segni e, dopo ogni infortunio o dubbio, aggiunge la prima giocata fatta prima del segno successivo."""
    marks = sorted(marks, key=lambda m: m[0])
    out = []
    for i, m in enumerate(marks):
        out.append(m)
        if m[1] in ("ret", "nret"):
            continue
        nxt = marks[i + 1][0] if i + 1 < len(marks) else 10 ** 9
        t = min((t for t in touches if m[0] < t < nxt), default=None)
        if t is not None:
            out.append([t, "seen"])
    return out


def _ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def news_marks(news, name, wall):
    """Notizie [(ora, titolo)] uscite durante la partita, con l'ora tradotta in secondi di gioco.
    wall è [(ora, sec)] in ordine. Fuori si accetta anche nel quarto d'ora dopo la fine."""
    out = []
    for when, text in news:
        k, ts = news_kind(text, name), _ts(when)
        if not k or ts < wall[0][0] or ts > wall[-1][0] + (900 if k == "nout" else 0):
            continue
        sec = next((s for t, s in wall if t >= ts), wall[-1][1])
        out.append([sec, k, text[:170]])
    return out


# ---------- archivio notizie per giocatore (ESPN fantasy): conserva tutta la stagione ----------
STORE = "espn_playernews.json"
NEWS = "https://site.api.espn.com/apis/fantasy/v2/games/ffl/news/players?days={d}&limit={n}&playerId={p}"


def store(raw):
    path = os.path.join(raw, STORE)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def update_news(raw, players, getj, days=None):
    """players {id: nome}; getj(url) -> json. Un giocatore nuovo si legge da inizio stagione, gli altri da pochi giorni."""
    from concurrent.futures import ThreadPoolExecutor
    db = store(raw)

    def one(pid):
        d = days if str(pid) in db and days else 10 if str(pid) in db else 170
        try:
            feed = (getj(NEWS.format(d=d, n=30 if d <= 5 else 100, p=pid)) or {}).get("feed") or []
        except Exception:                          # un giocatore che non risponde non ferma gli altri
            return pid, None
        return pid, [[x["published"], x.get("headline") or ""] for x in feed if x.get("type") == "Rotowire" and x.get("published")]

    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(one, players))
    for pid, L in res:
        if L is None:
            continue
        cur = (db.get(str(pid)) or {}).get("news") or []
        db[str(pid)] = {"name": players[pid], "news": sorted({(a, b) for a, b in cur} | {(a, b) for a, b in L})}
    with open(os.path.join(raw, STORE), "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False)
    return sum(L is not None for _, L in res)


def league_players(raw):
    """Chi è passato da una rosa della lega quest'anno: {id ESPN: nome}, dai tabellini di giornata."""
    import glob
    out = {}
    for path in glob.glob(os.path.join(raw, "espn_box_*.json")):
        with open(path, encoding="utf-8") as f:
            box = json.load(f)
        for m in box.get("schedule") or []:
            for side in ("home", "away"):
                t = m.get(side) or {}
                r = t.get("rosterForCurrentScoringPeriod") or t.get("rosterForMatchupPeriod") or {}
                for e in r.get("entries") or []:
                    n = ((e.get("playerPoolEntry") or {}).get("player") or {}).get("fullName")
                    if n:
                        out[e["playerId"]] = n
    return out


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
    ev, touch, wall, club = defaultdict(list), defaultdict(list), defaultdict(list), {}
    for (week, t, _), pid in by_week.items():
        club[(pid, week)] = t
    for r in rows(pbp):
        left = num(r, "game_seconds_remaining")
        if left is None:
            continue
        sec, week = int(max(0, 3600 - left)), str(int(num(r, "week") or 0))
        if r.get("time_of_day") not in (None, "", "NA"):
            for t in (r["home_team"], r["away_team"]):
                wall[(week, TEAM.get(t, t))].append((_ts(r["time_of_day"]), sec))
        for k in ("receiver_player_id", "rusher_player_id", "passer_player_id", "kicker_player_id"):
            if r.get(k) in gsis_to_espn:
                touch[(r[k], week)].append(sec)
        for t, n, what in TEXT.findall(r.get("desc") or ""):
            t = TEAM.get(t, t)
            pid = by_week.get((week, t, squeeze(n))) or by_team.get((t, squeeze(n)))
            if pid in gsis_to_espn:
                ev[(pid, week)].append([sec, "inj" if what.startswith("was") else "ret"])
    db = store(raw)
    for (pid, week), t in club.items():
        p = db.get(str(gsis_to_espn.get(pid)))
        w = sorted(wall.get((week, t)) or [])
        if p and w:
            n = news_marks(p["news"], p["name"], w)
            if n:
                ev[(pid, week)] += n
    out = defaultdict(dict)
    for (pid, week), e in ev.items():
        out[str(gsis_to_espn[pid])][week] = with_seen(e, touch.get((pid, week), []))
    return out


def _clock(pl):
    c = (pl.get("clock") or {}).get("value")
    if c is None:
        return None
    return int((((pl.get("period") or {}).get("number") or 1) - 1) * 900 + (900 - c))


def live(raw, scoreboard, players=None, getj=None):
    """Giornata in corso: {hurt: [[squadra, nome, sec, tipo]], touch: {id: [sec]}, news: {id: segni}}.
    I nomi delle giocate si abbinano ai giocatori nella pagina, che ha già l'elenco. players {id: (nome, id squadra)}
    sono le rose della lega; con getj si aggiornano prima le notizie di chi risulta acciaccato."""
    hurt, touch, wall = [], defaultdict(set), {}
    for e in scoreboard.get("events") or []:
        path = os.path.join(raw, "espn_plays", f"{e['id']}.json")
        comp = (e.get("competitions") or [{}])[0]
        if ((comp.get("status") or {}).get("type") or {}).get("state") == "pre" or not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            items = json.load(f).get("items") or []
        w = sorted((_ts(p["wallclock"]), _clock(p)) for p in items if p.get("wallclock") and _clock(p) is not None)
        for c in comp.get("competitors") or []:
            wall[str((c.get("team") or {}).get("id"))] = w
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
    players = {p: x for p, x in (players or {}).items() if wall.get(str(x[1]))}
    if getj:
        names = {squeeze(h[1].split(".", 1)[1]) for h in hurt}   # cognomi letti nelle giocate
        sick = {p: x[0] for p, x in players.items() if x[2] or squeeze(x[0].split(" ", 1)[-1]) in names}
        if sick:
            update_news(raw, sick, getj, days=5)
    db, news = store(raw), {}
    for p, x in players.items():
        m = news_marks((db.get(str(p)) or {}).get("news") or [], x[0], wall[str(x[1])])
        if m:
            news[str(p)] = m
    return {"hurt": hurt, "touch": {k: sorted(v) for k, v in touch.items()}, "news": news}
