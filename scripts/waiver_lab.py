#!/usr/bin/env python3
"""Laboratorio waiver: che cosa precede un breakout, misurato sulle stagioni 2019-2025.

Due parti, entrambe calcolate qui (nessuna dipendenza esterna, solo stdlib):

1. BACKTEST. Per ogni stagione chiusa e per ogni giornata di taglio k (4-13) si prende
   ogni giocatore "non ancora da titolare" (fuori dai top 24 RB/WR, top 12 TE/QB per punti a
   gara) e si misurano i segnali visibili a quel punto: utilizzo recente contro precedente,
   snap, target share, punti contro punti attesi dall'utilizzo (fortuna), assenza di un
   compagno davanti. L'esito è se nel resto della stagione è diventato da titolare.
   Una regressione logistica (per ruolo) pesa i segnali; si valida addestrando sugli anni
   precedenti e provando sugli ultimi due.
2. STAGIONE IN CORSO. Gli stessi segnali, calcolati sull'ultima giornata giocata, danno a
   ogni giocatore una probabilità di breakout e le etichette che la UI mostra: utilizzo
   vero, fortunato, sfortunato, ruolo in crescita, ruolo in calo, erede di un infortunato.

Uscita: dict serializzabile, messo in console.json come "wlab".
"""
import csv, json, math, os, random, re
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
VENDOR = os.path.join(ROOT, "data", "vendor")
BUILD = os.path.join(ROOT, "data", "build")

ABBR = {"LA": "LAR", "WAS": "WSH", "JAC": "JAX", "SD": "LAC", "OAK": "LV", "STL": "LAR"}
ab = lambda t: ABBR.get(t, t)
POSN = ("QB", "RB", "WR", "TE")
# "da titolare" nella NOSTRA lega: 4 squadre, 1 QB, 2 RB, 2 WR, 1 TE e un flex RB/WR ciascuna
# → 4 QB, 4 TE, circa 10 RB e 10 WR schierati ogni settimana; un posto di margine per i bye.
TOPN = {"QB": 5, "RB": 10, "WR": 10, "TE": 5}
norm = lambda s: re.sub(r"[^a-z]", "", re.sub(r"\s(jr|sr|iii|ii|iv)\.?$", "", (s or "").lower().strip()))
MANAGERS = {"riccardo97com": 1, "lasers": 2, "FedCom": 3, "Capi dei Pianeti": 4}


def f(v):
    try:
        return float(v) if v not in (None, "", "NA") else 0.0
    except ValueError:
        return 0.0


# ------------------------------------------------------------------ lettura dati
def load_season(y):
    """{gsis: {pos,name,team,games:{week:{...}}}} dalla stagione regolare, con gli snap."""
    p = os.path.join(RAW, "nflverse", f"stats_player_week_{y}.csv")
    if not os.path.exists(p):
        return None
    snaps = {}
    sp = os.path.join(RAW, "nflverse", f"snap_counts_{y}.csv")
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if r.get("game_type") != "REG":
                    continue
                snaps[(norm(r["player"]), ab(r["team"]), int(f(r["week"])))] = f(r["offense_pct"]) * 100
    out = {}
    with open(p, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r.get("season_type") != "REG" or r["position"] not in POSN:
                continue
            w = int(f(r["week"]))
            team = ab(r["team"])
            g = out.setdefault(r["player_id"], {"pos": r["position"], "name": r["player_display_name"],
                                                "team": team, "games": {}})
            g["team"] = team
            tgt, car = f(r["targets"]), f(r["carries"])
            g["games"][w] = {
                "pts": f(r["fantasy_points_ppr"]), "tgt": tgt, "car": car, "att": f(r["attempts"]),
                "ayd": f(r["receiving_air_yards"]), "tsh": f(r["target_share"]) * 100,
                "wopr": f(r["wopr"]), "team": team, "opp": ab(r["opponent_team"]),
                "snap": snaps.get((norm(r["player_display_name"]), team, w)),
            }
    return out


# ------------------------------------------------------------------ algebra minima
def solve(A, b):
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[piv] = M[piv], M[c]
        d = M[c][c] or 1e-12
        for r in range(n):
            if r != c:
                k = M[r][c] / d
                for j in range(c, n + 1):
                    M[r][j] -= k * M[c][j]
    return [M[i][n] / (M[i][i] or 1e-12) for i in range(n)]


def ols(X, y):
    d = len(X[0])
    A = [[sum(r[i] * r[j] for r in X) + (1e-6 if i == j else 0) for j in range(d)] for i in range(d)]
    b = [sum(r[i] * yy for r, yy in zip(X, y)) for i in range(d)]
    return solve(A, b)


def fit_logit(X, y, l2=2.0, iters=12):
    """Regressione logistica con ridge (Newton). X già standardizzato, intercetta in coda."""
    d = len(X[0]) + 1
    w = [0.0] * d
    for _ in range(iters):
        H = [[0.0] * d for _ in range(d)]
        g = [0.0] * d
        for r, yy in zip(X, y):
            z = w[-1] + sum(a * b for a, b in zip(w, r))
            p = 1 / (1 + math.exp(-max(-30, min(30, z))))
            s = p * (1 - p)
            rr = r + [1.0]
            for i in range(d):
                g[i] += (p - yy) * rr[i]
                for j in range(i, d):
                    H[i][j] += s * rr[i] * rr[j]
        for i in range(d):
            for j in range(i):
                H[i][j] = H[j][i]
            if i < d - 1:
                H[i][i] += l2
                g[i] += l2 * w[i]
        step = solve(H, g)
        w = [a - b for a, b in zip(w, step)]
        if max(abs(s) for s in step) < 1e-5:
            break
    return w


def auc(scores, labels):
    pairs = sorted(zip(scores, labels))
    pos = sum(labels)
    neg = len(labels) - pos
    if not pos or not neg:
        return None
    rank, s, i = 0, 0.0, 0
    while i < len(pairs):
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        avg = (i + j + 1) / 2
        s += avg * sum(l for _, l in pairs[i:j])
        i = j
    return (s - pos * (pos + 1) / 2) / (pos * neg)


# ------------------------------------------------------------------ utilizzo atteso (xFP)
XF = {"QB": ("att", "car"), "RB": ("car", "tgt", "ayd"), "WR": ("tgt", "ayd"), "TE": ("tgt", "ayd")}


def fit_xfp(seasons):
    """Punti PPR attesi dall'sola utilizzo, per ruolo (minimi quadrati, senza intercetta)."""
    coef = {}
    for pos, keys in XF.items():
        X, y = [], []
        for S in seasons.values():
            for pl in S.values():
                if pl["pos"] != pos:
                    continue
                for g in pl["games"].values():
                    X.append([g[k] for k in keys])
                    y.append(g["pts"])
        coef[pos] = ols(X, y) if X else [0] * len(keys)
    return coef


def xfp(coef, pos, g):
    return sum(c * g[k] for c, k in zip(coef[pos], XF[pos]))


# ------------------------------------------------------------------ segnali a una giornata di taglio
FEATS = ["ppgL", "oppL", "dOpp", "tshL", "dTsh", "snapL", "dSnap", "luck", "xfpL", "vac", "ppgS", "team", "avail"]
FLAB = {
    "ppgL": "Punti a gara ultime 3", "oppL": "Opportunità a gara (corse+target)", "dOpp": "Salto di opportunità",
    "tshL": "Target share", "dTsh": "Salto di target share", "snapL": "Snap in attacco", "dSnap": "Salto di snap",
    "luck": "Punti sopra l'atteso (fortuna)", "xfpL": "Punti attesi dall'utilizzo", "vac": "Opportunità lasciate da compagni assenti",
    "ppgS": "Punti a gara di stagione", "team": "Forza dell'attacco", "avail": "Presenze (salute)"}


def mean(a):
    a = list(a)
    return sum(a) / len(a) if a else None


def team_tables(S):
    """punti a gara di squadra e settimane giocate, dai giocatori."""
    tw = defaultdict(lambda: defaultdict(float))
    for pl in S.values():
        for w, g in pl["games"].items():
            tw[g["team"]][w] += g["pts"]
    return tw


def features(pl, k, coef, S, tw, by_team_pos):
    """Segnali del giocatore con i dati fino alla giornata k (None se non valutabile)."""
    pos = pl["pos"]
    wk = sorted(w for w in pl["games"] if w <= k)
    L = [w for w in wk if w >= k - 2]
    E = [w for w in wk if w < k - 2]
    if len(L) < 2 or len(wk) < 3:
        return None
    G = pl["games"]
    opp = lambda g: g["att"] * 0.35 + g["car"] if pos == "QB" else g["tgt"] + g["car"]
    oppL = mean(opp(G[w]) for w in L)
    oppE = mean(opp(G[w]) for w in E)
    tshL = mean(G[w]["tsh"] for w in L) if pos != "QB" else 0.0
    tshE = mean(G[w]["tsh"] for w in E) if E and pos != "QB" else None
    sn = [G[w]["snap"] for w in L if G[w]["snap"] is not None]
    se = [G[w]["snap"] for w in E if G[w]["snap"] is not None]
    snapL = mean(sn)
    snapE = mean(se)
    ppgL = mean(G[w]["pts"] for w in L)
    xfpL = mean(xfp(coef, pos, G[w]) for w in L)
    ppgS = mean(G[w]["pts"] for w in wk)
    # compagni assenti nelle ultime due giornate con ruolo pesante prima
    vac = 0.0
    team = pl["team"]
    grp = ("RB",) if pos == "RB" else ("WR", "TE") if pos in ("WR", "TE") else ()
    tweeks = {w for w, v in tw[team].items() if w <= k}
    recent = sorted(tweeks)[-2:]
    for mate in by_team_pos.get((team, grp), ()) if grp else ():
        if mate is pl:
            continue
        before = [w for w in mate["games"] if w < (recent[0] if recent else k)]
        if len(before) < 2:
            continue
        absent = all(w not in mate["games"] for w in recent) and len(recent) == 2
        if absent:
            vac += mean((mate["games"][w]["tgt"] + mate["games"][w]["car"]) for w in before[-4:])
    gm = len([w for w in tweeks])
    tp = mean(tw[team][w] for w in tweeks) or 0
    return {
        "ppgL": ppgL, "oppL": oppL, "dOpp": (oppL - oppE) if oppE is not None else 0.0,
        "tshL": tshL, "dTsh": (tshL - tshE) if tshE is not None else 0.0,
        "snapL": snapL if snapL is not None else -1, "dSnap": (snapL - snapE) if snapL is not None and snapE is not None else 0.0,
        "luck": ppgL - xfpL, "xfpL": xfpL, "vac": min(vac, 25.0), "ppgS": ppgS, "team": tp,
        "avail": len(wk) / max(1, gm),
    }


def index_team_pos(S):
    idx = defaultdict(list)
    for pl in S.values():
        grp = ("RB",) if pl["pos"] == "RB" else ("WR", "TE") if pl["pos"] in ("WR", "TE") else ()
        if grp:
            idx[(pl["team"], grp)].append(pl)
    return idx


def rank_cut(values, n):
    vs = sorted(values, reverse=True)
    return vs[n - 1] if len(vs) >= n else (vs[-1] if vs else 0)


def build_rows(y, S, coef):
    """Righe (giocatore, taglio k) con segnali ed esito per una stagione chiusa."""
    tw = team_tables(S)
    idx = index_team_pos(S)
    maxw = max((w for pl in S.values() for w in pl["games"]), default=0)
    rows = []
    for k in range(4, min(14, maxw - 3)):
        # soglie per ruolo: ppg a stagione fino a k e ppg nel resto
        sofar, rest = defaultdict(list), defaultdict(list)
        for pl in S.values():
            a = [pl["games"][w]["pts"] for w in pl["games"] if w <= k]
            b = [pl["games"][w]["pts"] for w in pl["games"] if k < w <= 18]
            if len(a) >= 3:
                sofar[pl["pos"]].append(mean(a))
            if len(b) >= 3:
                rest[pl["pos"]].append(mean(b))
        cutS = {p: rank_cut(sofar[p], TOPN[p]) for p in POSN}
        cutR = {p: rank_cut(rest[p], TOPN[p]) for p in POSN}
        for gs, pl in S.items():
            pos = pl["pos"]
            ft = features(pl, k, coef, S, tw, idx)
            if not ft or ft["ppgS"] >= cutS[pos]:
                continue                      # già da titolare: non è un waiver
            if ft["oppL"] < (6 if pos == "QB" else 4):
                continue                      # senza utilizzo non c'è nulla da scoprire
            b = [pl["games"][w]["pts"] for w in pl["games"] if k < w <= 18]
            if len(b) < 3:
                continue
            ros = mean(b)
            rows.append({"y": y, "k": k, "gsis": gs, "pos": pos, "name": pl["name"], "team": pl["team"],
                         "f": ft, "ros": ros, "pos_y": 1 if ros >= cutR[pos] else 0})
    return rows


def standardize(rows, pos):
    X = [[r["f"][n] for n in FEATS] for r in rows if r["pos"] == pos]
    mu = [mean(c) for c in zip(*X)]
    sd = [math.sqrt(mean((v - m) ** 2 for v in c)) or 1.0 for c, m in zip(zip(*X), mu)]
    return mu, sd


def zrow(ft, mu, sd):
    return [(ft[n] - m) / s for n, m, s in zip(FEATS, mu, sd)]


def fit_models(rows, years=None):
    models = {}
    for pos in POSN:
        R = [r for r in rows if r["pos"] == pos and (years is None or r["y"] in years)]
        if len(R) < 80 or sum(r["pos_y"] for r in R) < 8:
            continue
        mu, sd = standardize(R, pos)
        w = fit_logit([zrow(r["f"], mu, sd) for r in R], [r["pos_y"] for r in R])
        models[pos] = {"mu": mu, "sd": sd, "w": w}
    return models


def predict(m, ft):
    z = m["w"][-1] + sum(a * b for a, b in zip(m["w"], zrow(ft, m["mu"], m["sd"])))
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


# ------------------------------------------------------------------ casi storici
def drafted_names(y):
    """{nome normalizzato: (manager, pick)} dei 60 scelti nella draft della lega Topina."""
    p = os.path.join(VENDOR, "drafts", f"draft_data_{y}.json")
    out = {}
    if os.path.exists(p):
        d = json.load(open(p, encoding="utf-8"))
        for team, picks in (d.get("teams") or {}).items():
            for pk in picks:
                out[norm(pk["name"])] = (team, pk["pick"])
    return out


def first_starts(y):
    """{nome normalizzato: (manager, settimana)} prima volta schierato da uno dei 4 manager."""
    p = os.path.join(VENDOR, "archive", f"fantasy_data_{y}.json")
    out = {}
    if not os.path.exists(p):
        return out
    d = json.load(open(p, encoding="utf-8"))
    for wk in sorted(d["weeks"], key=int):
        for m in d["weeks"][wk]["matchups"]:
            for side in ("team1", "team2"):
                t = m.get(side) or {}
                for s in t.get("starters") or []:
                    out.setdefault(norm(s.get("name")), (t.get("name"), int(wk)))
    return out


def adp_of(y):
    p = os.path.join(RAW, "ffc", f"adp_{y}.json")
    if not os.path.exists(p):
        return {}
    try:
        return {norm(x["name"]): x["adp"] for x in json.load(open(p, encoding="utf-8")).get("players", [])}
    except (ValueError, KeyError):
        return {}


def history_cases(seasons, models, coef):
    """I giocatori non scelti nella draft Topina (solo 60 scelte: restano liberi anche i big) che sono
    finiti da titolari, con la serie partita per partita e la giornata in cui il segnale era già visibile."""
    cases = []
    for y, S in seasons.items():
        dr, st, adp = drafted_names(y), first_starts(y), adp_of(y)
        tw = team_tables(S)
        idx = index_team_pos(S)
        fin = defaultdict(list)
        for gs, pl in S.items():
            gms = [w for w in pl["games"] if w <= 18]
            if len(gms) >= 8:
                fin[pl["pos"]].append((sum(pl["games"][w]["pts"] for w in gms) / len(gms), gs))
        for pos in POSN:
            top = sorted(fin[pos], reverse=True)[:TOPN[pos]]
            for rk, (ppg, gs) in enumerate(top, 1):
                pl = S[gs]
                nm = norm(pl["name"])
                if nm in dr:
                    continue
                m = models.get(pos)
                best = None
                if m:
                    for k in range(3, 15):
                        ft = features(pl, k, coef, S, tw, idx)
                        if not ft:
                            continue
                        pr = predict(m, ft)
                        if best is None:
                            best = (k, ft, pr, True)            # primo punto valutabile
                        if pr >= 0.12 and ft["ppgS"] < ppg * 0.9:
                            best = (k, ft, pr, False)
                            break
                if not best:
                    continue
                k, ft, pr, early = best
                G = pl["games"]
                after = [G[w]["pts"] for w in G if w > k and w <= 18]
                before = [G[w]["pts"] for w in G if w <= k]
                taken = st.get(nm)
                opp = lambda g: g["att"] * 0.35 + g["car"] if pos == "QB" else g["tgt"] + g["car"]
                cases.append({
                    "y": y, "name": pl["name"], "pos": pos, "team": pl["team"], "rk": rk,
                    "adp": adp.get(nm), "k": k, "early": early, "p": round(pr, 3), "ppg": round(ppg, 1),
                    "ppgBefore": round(mean(before), 1), "ppgAfter": round(mean(after), 1) if after else None,
                    "oppL": round(ft["oppL"], 1), "dOpp": round(ft["dOpp"], 1), "tshL": round(ft["tshL"], 1),
                    "dSnap": round(ft["dSnap"], 1), "vac": round(ft["vac"], 1), "luck": round(ft["luck"], 1),
                    "gain": round(sum(after) - mean(before) * len(after), 0) if after else 0,
                    "firstBy": taken[0] if taken else None, "firstWk": taken[1] if taken else None,
                    "mine": bool(taken and MANAGERS.get(taken[0]) == 3),
                    "series": [[w, round(G[w]["pts"], 1), round(opp(G[w]), 1),
                                None if G[w]["snap"] is None else round(G[w]["snap"])] for w in sorted(G) if w <= 18],
                })
    cases.sort(key=lambda c: (-c["y"], c["rk"]))
    return cases


# ------------------------------------------------------------------ segnali in tabella
SIGNALS = [
    ("opp_up", "Utilizzo in salita (+3 opportunità a gara rispetto a prima)", lambda f: f["dOpp"] >= 3),
    ("snap_up", "Snap in salita (+10 punti)", lambda f: f["dSnap"] >= 10),
    ("tsh_up", "Target share in salita (+5 punti)", lambda f: f["dTsh"] >= 5),
    ("vacancy", "Un compagno con ruolo pesante è assente", lambda f: f["vac"] >= 6),
    ("unlucky", "Utilizzo buono ma punti sotto l'atteso (-2)", lambda f: f["luck"] <= -2 and f["oppL"] >= 8),
    ("lucky", "Punti molto sopra l'atteso (+4): fortuna", lambda f: f["luck"] >= 4),
    ("usage", "Utilizzo già alto (10+ opportunità a gara)", lambda f: f["oppL"] >= 10),
    ("snap_hi", "Snap oltre il 65%", lambda f: f["snapL"] >= 65),
    ("offense", "Attacco forte (squadra sopra la media)", lambda f: f["team"] >= 85),
    ("fragile", "Salta spesso le partite (presenze < 80%)", lambda f: f["avail"] < 0.8),
]


def signal_table(rows):
    base = mean(r["pos_y"] for r in rows)
    out = []
    for sid, lab, fn in SIGNALS:
        sub = [r for r in rows if fn(r["f"])]
        if len(sub) < 30:
            continue
        rate = mean(r["pos_y"] for r in sub)
        out.append({"id": sid, "l": lab, "n": len(sub), "rate": round(rate * 100, 1), "lift": round(rate / base, 2)})
    return {"base": round(base * 100, 1), "n": len(rows), "signals": out}


# ------------------------------------------------------------------ studio (pagina Analysis)
def met(ft, pos):
    """Le regole rispettate da un giocatore: le stesse per lo studio e per i liberi di oggi."""
    return [sid for sid, _, fn in SIGNALS if fn(ft)]


def share_ci(cl, base_cl, reps=400, seed=7):
    """Intervallo all'80% e al 95% di quota e rapporto con la media. Si ricampionano i giocatori-stagione, non
    le righe: lo stesso giocatore compare in più giornate e contarlo ogni volta farebbe sembrare tutto più certo."""
    keys = list(base_cl)
    rnd = random.Random(seed)
    R, L = [], []
    for _ in range(reps):
        a = b = c = d = 0
        for _ in keys:
            k = keys[int(rnd.random() * len(keys))]
            n0, y0 = base_cl[k]
            c += n0
            d += y0
            if k in cl:
                a += cl[k][0]
                b += cl[k][1]
        if a and d:
            R.append(b / a)
            L.append((b / a) / (d / c))
    q = lambda v, p: sorted(v)[int(p * (len(v) - 1))]
    return [round(q(R, .025) * 100, 1), round(q(R, .975) * 100, 1)], [round(q(L, .025), 2), round(q(L, .975), 2)]


def clusters(rows):
    o = {}
    for r in rows:
        z = o.setdefault((r["y"], r["gsis"]), [0, 0])
        z[0] += 1
        z[1] += r["pos_y"]
    return o


def study_line(sub, R, base_cl, years):
    """Quota di chi diventa titolare fra le righe sub, contro tutte le righe R dello stesso ruolo."""
    rate, base = mean(r["pos_y"] for r in sub), mean(r["pos_y"] for r in R)
    cl = clusters(sub)
    ci, lci = share_ci(cl, base_cl)
    yr = []
    for y in years:
        a = [r["pos_y"] for r in sub if r["y"] == y]
        b = [r["pos_y"] for r in R if r["y"] == y]
        yr.append([y, len(a), round(mean(a) * 100, 1) if a else None, round(mean(b) * 100, 1) if b else None])
    good = sum(1 for x in yr if x[2] is not None and x[2] > x[3])
    bad = sum(1 for x in yr if x[2] is not None and x[2] < x[3])
    # regge solo se l'incertezza non tocca la media e se si ripete in almeno 5 anni su 7
    need = math.ceil(len(years) * .7)
    big = abs(rate / base - 1) >= .15 if base else False      # una regola vera ma che non cambia nulla non serve
    ok = 1 if big and lci[0] > 1 and good >= need else -1 if big and lci[1] < 1 and bad >= need else 0
    return {"n": len(sub), "pl": len(cl), "rate": round(rate * 100, 1), "ci": ci, "lift": round(rate / base, 2) if base else 0,
            "lci": lci, "yr": yr, "good": good, "ok": ok,
            "b": round(mean(r["f"]["ppgS"] for r in sub), 1), "a": round(mean(r["ros"] for r in sub), 1)}


def study(rows, years, alert):
    """Che cosa precede davvero un titolare: regole per ruolo, coppie, segnale nuovo o vecchio, momento della stagione."""
    for r in rows:
        r["s"] = met(r["f"], r["pos"])
    out = {"rules": {}, "base": {}, "pairs": [], "lab": {sid: lab for sid, lab, _ in SIGNALS}}
    for pos in ("ALL",) + POSN:
        R = [r for r in rows if pos == "ALL" or r["pos"] == pos]
        bc = clusters(R)
        out["base"][pos] = {"n": len(R), "pl": len(bc), "rate": round(mean(r["pos_y"] for r in R) * 100, 1)}
        out["rules"][pos] = {}
        for sid, _, _ in SIGNALS:
            sub = [r for r in R if sid in r["s"]]
            if len(sub) >= 60 and len(clusters(sub)) >= 25:
                out["rules"][pos][sid] = study_line(sub, R, bc, years)
    # coppie: scelte sugli anni fino a due fa, riprovate sugli ultimi due (altrimenti fra tante vince il caso)
    cut = years[-2]
    ids = [x[0] for x in SIGNALS]
    for pos in POSN:
        A = [r for r in rows if r["pos"] == pos and r["y"] < cut]
        B = [r for r in rows if r["pos"] == pos and r["y"] >= cut]
        L = []
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                x = [r for r in A if a in r["s"] and b in r["s"]]
                if len(x) >= 80 and len(clusters(x)) >= 30:
                    L.append((mean(r["pos_y"] for r in x), a, b, len(x)))
        for rt, a, b, n in sorted(L, reverse=True)[:3]:
            z = [r for r in B if a in r["s"] and b in r["s"]]
            out["pairs"].append({"pos": pos, "a": a, "b": b, "n": n, "rate": round(rt * 100, 1),
                                 "base": round(mean(r["pos_y"] for r in A) * 100, 1), "n2": len(z),
                                 "rate2": round(mean(r["pos_y"] for r in z) * 100, 1) if len(z) >= 20 else None,
                                 "base2": round(mean(r["pos_y"] for r in B) * 100, 1)})
    # probabilità del modello su anni mai visti: ogni anno è previsto da un modello che non lo conosce
    for y in years:
        m = fit_models(rows, [q for q in years if q != y])
        for r in rows:
            if r["y"] == y:
                r["p"] = predict(m[r["pos"]], r["f"]) if r["pos"] in m else None
    ser = {}
    for r in rows:
        ser.setdefault((r["y"], r["gsis"]), {})[r["k"]] = r["p"]
    cal = []
    for lo, hi in ((0, .05), (.05, .1), (.1, .2), (.2, .35), (.35, 1.01)):
        x = [r for r in rows if r["p"] is not None and lo <= r["p"] < hi]
        if len(x) >= 25:
            c = clusters(x)
            ci, _ = share_ci(c, c, 300)
            cal.append({"lo": lo, "hi": min(hi, 1), "n": len(x), "pl": len(c), "rate": round(mean(r["pos_y"] for r in x) * 100, 1), "ci": ci,
                        "b": round(mean(r["f"]["ppgS"] for r in x), 1), "a": round(mean(r["ros"] for r in x), 1)})
    out["calib"] = cal
    kind = defaultdict(list)
    for r in rows:
        s, p = ser[(r["y"], r["gsis"])], r["p"]
        q, q2 = s.get(r["k"] - 1), s.get(r["k"] - 2)
        if p is None or q is None or q2 is None:
            continue
        on = [v >= alert for v in (q2, q, p)]
        kind["old" if all(on) else "new" if on[2] else "lost" if on[1] or on[0] else "off"].append(r)
    out["state"] = []
    for k in ("old", "new", "lost", "off"):
        c = clusters(kind[k])
        ci, _ = share_ci(c, c, 300)
        out["state"].append({"k": k, "n": len(kind[k]), "pl": len(c), "rate": round(mean(r["pos_y"] for r in kind[k]) * 100, 1), "ci": ci})
    out["weeks"] = []
    for k in sorted({r["k"] for r in rows}):
        x = [r for r in rows if r["k"] == k]
        z = [r for r in x if r["p"] is not None and r["p"] >= alert]
        out["weeks"].append([k, len(x), round(mean(r["pos_y"] for r in x) * 100, 1), len(z), round(mean(r["pos_y"] for r in z) * 100, 1) if z else None])
    return out


# ------------------------------------------------------------------ stagione in corso
def current(y, S, models, coef, inj_rows):
    """Segnali e probabilità di tutti i giocatori della stagione corrente."""
    tw = team_tables(S)
    idx = index_team_pos(S)
    k = max((w for pl in S.values() for w in pl["games"]), default=0)
    # QB titolare per squadra: ultima giornata contro media
    qb_att = defaultdict(lambda: defaultdict(dict))
    for gs, pl in S.items():
        if pl["pos"] == "QB":
            for w, g in pl["games"].items():
                qb_att[g["team"]][w][gs] = g["att"]
    inj = {}
    for r in inj_rows:
        if r.get("report_status") in ("Out", "Doubtful"):
            inj.setdefault(r["gsis_id"], {})[int(f(r["week"]))] = (r["report_status"], r.get("report_primary_injury"))
    out = {}
    for gs, pl in S.items():
        pos = pl["pos"]
        ft = features(pl, k, coef, S, tw, idx)
        if not ft:
            continue
        m = models.get(pos)
        p = predict(m, ft) if m else None
        ps = []
        if m:
            for kk in range(max(3, k - 7), k + 1):
                fk = features(pl, kk, coef, S, tw, idx)
                ps.append(None if not fk else round(predict(m, fk), 3))
        tags = []
        if ft["luck"] >= 4 and ft["oppL"] < 12:
            tags.append("lucky")
        if ft["luck"] <= -2.5 and ft["oppL"] >= 8:
            tags.append("unlucky")
        if ft["dOpp"] >= 3 or ft["dSnap"] >= 10 or ft["dTsh"] >= 5:
            tags.append("rising")
        if ft["dOpp"] <= -3 or ft["dSnap"] <= -10 or ft["dTsh"] <= -5:
            tags.append("falling")
        if ft["vac"] >= 6:
            tags.append("heir")
        # cambio di QB titolare
        qbchg = None
        if pos in ("WR", "TE", "RB"):
            weeks = sorted(qb_att[pl["team"]])
            if len(weeks) >= 4:
                top_last = max(qb_att[pl["team"]][weeks[-1]].items(), key=lambda kv: kv[1], default=(None, 0))[0]
                top_prev = max(qb_att[pl["team"]][weeks[-3]].items(), key=lambda kv: kv[1], default=(None, 0))[0]
                if top_last and top_prev and top_last != top_prev:
                    qbchg = S[top_last]["name"]
                    tags.append("qb")
        out[gs] = {
            "p": None if p is None else round(p, 3), "pos": pos,
            "oppL": round(ft["oppL"], 1), "dOpp": round(ft["dOpp"], 1), "tshL": round(ft["tshL"], 1),
            "dTsh": round(ft["dTsh"], 1), "snapL": None if ft["snapL"] < 0 else round(ft["snapL"], 0),
            "dSnap": round(ft["dSnap"], 1), "luck": round(ft["luck"], 1), "xfpL": round(ft["xfpL"], 1),
            "ppgL": round(ft["ppgL"], 1), "ppgS": round(ft["ppgS"], 1), "vac": round(ft["vac"], 1),
            "team": round(ft["team"], 0), "avail": round(ft["avail"], 2), "tags": tags, "qb": qbchg,
            "ps": ps, "sig": met(ft, pos),
        }
    return out, k


# ------------------------------------------------------------------ ingresso
def build(season):
    years = [yy for yy in range(2019, season) if os.path.exists(os.path.join(RAW, "nflverse", f"stats_player_week_{yy}.csv"))]
    cache = os.path.join(BUILD, "wlab_model.json")
    sig = f"v5|{years}|{os.path.getsize(os.path.join(RAW, 'nflverse', f'stats_player_week_{years[-1]}.csv'))}" if years else ""
    hist = None
    if os.path.exists(cache):
        try:
            c = json.load(open(cache, encoding="utf-8"))
            if c.get("sig") == sig:
                hist = c
        except ValueError:
            pass
    seasons = None
    if hist is None:
        seasons = {yy: load_season(yy) for yy in years}
        seasons = {yy: s for yy, s in seasons.items() if s}
        coef = fit_xfp(seasons)
        rows = []
        for yy, S in seasons.items():
            rows += build_rows(yy, S, coef)
        models = fit_models(rows)
        # validazione onesta: addestra fino a due anni fa, prova sugli ultimi due
        val = {}
        if len(years) >= 4:
            cut = years[-2]
            tr = fit_models(rows, [yy for yy in years if yy < cut])
            for pos, m in tr.items():
                te = [r for r in rows if r["pos"] == pos and r["y"] >= cut]
                if te:
                    a = auc([predict(m, r["f"]) for r in te], [r["pos_y"] for r in te])
                    top = sorted(te, key=lambda r: -predict(m, r["f"]))[: max(1, len(te) // 10)]
                    val[pos] = {"auc": None if a is None else round(a, 3), "n": len(te),
                                "base": round(mean(r["pos_y"] for r in te) * 100, 1),
                                "top10": round(mean(r["pos_y"] for r in top) * 100, 1)}
        calib, alert, strong = [], 0.15, 0.3
        if len(years) >= 4:
            te_all = []
            for pos, m in tr.items():
                te_all += [(predict(m, r["f"]), r["pos_y"]) for r in rows if r["pos"] == pos and r["y"] >= cut]
            base_te = mean(y for _, y in te_all)
            for lo, hi in ((0, .05), (.05, .1), (.1, .2), (.2, .35), (.35, 1.01)):
                sub = [y for p, y in te_all if lo <= p < hi]
                if sub:
                    calib.append({"lo": lo, "hi": min(hi, 1), "n": len(sub), "rate": round(mean(sub) * 100, 1)})
            alert, strong = None, None
            for t in (.08, .1, .12, .15, .18, .2, .25, .3, .35, .4, .5):
                sub = [y for p, y in te_all if p >= t]
                if len(sub) < 25:
                    break
                if alert is None and mean(sub) >= 2 * base_te:
                    alert = t
                if strong is None and mean(sub) >= 3 * base_te:
                    strong = t
            alert = alert or 0.15
            strong = strong or round(alert * 1.8, 2)
        std = study(rows, years, alert)
        cases = history_cases(seasons, models, coef)
        weights = {}
        for pos, m in models.items():
            weights[pos] = sorted(({"f": n, "l": FLAB[n], "w": round(w, 3)} for n, w in zip(FEATS, m["w"])),
                                  key=lambda x: -abs(x["w"]))
        hist = {"sig": sig, "coef": coef, "models": models, "validation": val,
                "signals": signal_table(rows), "cases": cases, "weights": weights, "calib": calib, "alert": alert, "strong": strong,
                "years": years, "rows": len(rows), "study": std}
        os.makedirs(BUILD, exist_ok=True)
        json.dump(hist, open(cache, "w", encoding="utf-8"), separators=(",", ":"))
    cur = load_season(season)
    players, k = ({}, 0)
    if cur:
        inj_p = os.path.join(RAW, "nflverse", f"injuries_{season}.csv")
        inj_rows = list(csv.DictReader(open(inj_p, encoding="utf-8"))) if os.path.exists(inj_p) else []
        players, k = current(season, cur, hist["models"], hist["coef"], inj_rows)
    return {"years": hist["years"], "rows": hist["rows"], "validation": hist["validation"],
            "signals": hist["signals"], "cases": hist["cases"], "weights": hist["weights"],
            "calib": hist["study"]["calib"], "study": hist["study"], "alert": hist.get("alert", 0.15), "strong": hist.get("strong", 0.3),
            "topn": TOPN,
            "week": k, "players": players}


if __name__ == "__main__":
    import sys
    out = build(int(sys.argv[1]) if len(sys.argv) > 1 else 2026)
    print(json.dumps(out["validation"], indent=1))
    print(json.dumps(out["signals"], indent=1)[:1800])
    for c in out["cases"][:15]:
        print(c)
    print(len(out["players"]), "giocatori in stagione, giornata", out["week"])
