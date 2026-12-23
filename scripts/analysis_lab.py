#!/usr/bin/env python3
"""Laboratorio delle decisioni: che cosa fa vincere in questa lega e come si drafta meglio.

Tutto su stagioni chiuse 2019-2025 (archivio della lega, ADP storici FFC, punti PPR nflverse)
più, per gli errori, la stagione in corso.

  wins      28 squadre-stagioni: quanto pesano media e oscillazione sulle vittorie; quanto ogni
            reparto sposta lo scarto delle partite; vittorie per numero di titolari da 25+ punti
  steady    costanti contro ballerini a parità di media, da sfavorito, alla pari e da favorito
  repeat    quanto media, costanza e partite da 25+ si ripetono l'anno dopo
  stars     quanti dei migliori di una stagione lo restano la stagione dopo
  strategy  draft simulati a 4 squadre su ogni stagione: stessi avversari (ADP con rumore), cambia
            solo la regola nei primi giri. Il punteggio usa la formazione scelta prima di sapere
            i punti e i liberi disponibili (il terzo migliore del ruolo, perché gli altri competono)
  hits      quanto rende davvero ogni ruolo per fascia di giri, e quante scelte falliscono
  errors    per ogni manager e stagione: punti lasciati in panchina, partite perse per questo,
            resa delle scelte contro quello che quella scelta rende di solito

Le stagioni chiuse non cambiano: il risultato resta in data/build/analysis_model.json e si
ricalcola solo se cambia VERSION. Fuori dal calcolo: kicker e difese nel simulatore
(nflverse non ha i loro punti fantasy).
"""
import csv, json, math, os, random, re, statistics as S, subprocess, sys, unicodedata
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(ROOT, "data", "vendor")
RAW = os.path.join(ROOT, "data", "raw")
CACHE = os.path.join(ROOT, "data", "build", "analysis_model.json")
VERSION = 4
YEARS = list(range(2019, 2026))
OWNER = {"riccardo97com": 1, "lasers": 2, "FedCom": 3, "Capi dei Pianeti": 4}
POS4 = ("QB", "RB", "WR", "TE")
REPL = {"QB": 5, "RB": 11, "WR": 11, "TE": 5}      # primo che resta fuori dai titolari in 4 squadre
SIMS = 14

r1 = lambda v, d=2: None if v is None else round(v, d)
Phi = lambda z: 0.5 * (1 + math.erf(z / math.sqrt(2)))


def corr(x, y):
    if len(x) < 4:
        return None
    mx, my = S.mean(x), S.mean(y)
    a = math.sqrt(sum((v - mx) ** 2 for v in x) * sum((v - my) ** 2 for v in y))
    return sum((p - mx) * (q - my) for p, q in zip(x, y)) / a if a else None


def norm(n):
    n = unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().lower()
    n = re.sub(r"[.'’\-]", "", n)
    return re.sub(r"\s+(jr|sr|ii|iii|iv|v)$", "", n).strip()


def nfl_year(y):
    """{nome|ruolo: {giornata: punti PPR}} della stagione regolare."""
    out = defaultdict(dict)
    with open(os.path.join(RAW, "nflverse", f"stats_player_week_{y}.csv"), newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["season_type"] == "REG" and r["position"] in POS4 + ("FB",):
                pos = "RB" if r["position"] == "FB" else r["position"]
                out[norm(r["player_display_name"]) + "|" + pos][int(r["week"])] = float(r["fantasy_points_ppr"] or 0)
    return out


def archive(y):
    with open(os.path.join(VENDOR, "archive", f"fantasy_data_{y}.json"), encoding="utf-8") as f:
        return json.load(f)["weeks"]


def pts(s):
    try:
        return float(s.get("fantasy_points") or 0)
    except ValueError:
        return 0.0


def best_lineup(rows):
    """Punti della formazione migliore: rows = [(ruolo, punti)]."""
    by = defaultdict(list)
    for p, v in rows:
        by[p].append(v)
    for v in by.values():
        v.sort(reverse=True)
    t = 0.0
    for p, n in (("QB", 1), ("TE", 1), ("K", 1), ("DEF", 1), ("RB", 2), ("WR", 2)):
        t += sum(by[p][:n])
    fx = by["RB"][2:3] + by["WR"][2:3]
    return t + (max(fx) if fx else 0)


def league_games():
    """Ogni partita di lega: due lati con totale, punti per reparto e formazione migliore."""
    out = []
    for y in YEARS:
        for w, wk in archive(y).items():
            for m in wk["matchups"]:
                side = []
                for k in ("team1", "team2"):
                    t = m[k]
                    try:
                        tot = float(t["score"])
                    except (ValueError, TypeError):
                        tot = 0
                    st = [(s.get("position_in_team") or s["position"], pts(s), s["position"], s["name"]) for s in t["starters"]]
                    be = [(s.get("position_in_team") or "", pts(s), "BN", s["name"]) for s in t.get("bench") or []]
                    side.append({"t": OWNER.get(t["name"]), "tot": tot, "st": st, "be": be})
                if all(s["tot"] > 0 and s["t"] for s in side):
                    out.append((y, int(w), side[0], side[1]))
    return out


def wins_block(G):
    ts = defaultdict(list)
    big = defaultdict(lambda: [0, 0])
    slot = defaultdict(list)
    tot = []
    marg = []
    byw = defaultdict(dict)
    for y, w, a, b in G:
        marg.append(abs(a["tot"] - b["tot"]))
        for me, op in ((a, b), (b, a)):
            ts[(y, me["t"])].append((me["tot"], me["tot"] > op["tot"]))
            byw[(y, w)][me["t"]] = me["tot"]
            n = min(4, sum(1 for s in me["st"] if s[1] >= 25))
            big[n][0] += me["tot"] > op["tot"]
            big[n][1] += 1
        d = {}
        for p in ("QB", "RB", "WR", "TE", "K", "DEF"):
            d[p] = sum(s[1] for s in a["st"] if s[0] == p) - sum(s[1] for s in b["st"] if s[0] == p)
        T = sum(d.values())
        tot.append(T)
        for p, v in d.items():
            slot[p].append(v)
    var = sum(v * v for v in tot)
    share = {p: sum(x * t for x, t in zip(v, tot)) / var for p, v in slot.items()}
    lg = {y: S.mean(v for (yy, _), L in ts.items() if yy == y for v, _ in L) for y in YEARS}
    pts_ = []
    for (y, t), L in sorted(ts.items()):
        v = [x for x, _ in L]
        ap = [0, 0]
        for (yy, w), sc in byw.items():
            if yy == y and t in sc:
                for o, x in sc.items():
                    if o != t:
                        ap[0] += sc[t] > x
                        ap[1] += 1
        pts_.append({"y": y, "t": t, "mu": r1(S.mean(v) - lg[y], 1), "avg": r1(S.mean(v), 1), "sd": r1(S.stdev(v), 1),
                     "w": sum(k for _, k in L), "g": len(L), "ap": r1(ap[0] / max(1, ap[1]), 3)})
    wp = [p["w"] / p["g"] for p in pts_]
    return {"games": len(G), "margin": r1(S.mean(marg), 1), "median": r1(S.median(marg), 1),
            "close": r1(sum(m < 10 for m in marg) / len(marg), 3), "sdTeam": r1(S.mean(p["sd"] for p in pts_), 1),
            "sdMargin": r1(math.sqrt(S.mean(t * t for t in tot)), 1),
            "rMu": r1(corr([p["mu"] for p in pts_], wp)), "rSd": r1(corr([p["sd"] for p in pts_], wp)),
            "rAp": r1(corr([p["ap"] for p in pts_], wp)), "seasons": pts_,
            "share": {p: r1(v, 3) for p, v in share.items()},
            "big": {str(k): {"p": r1(v[0] / v[1], 3), "n": v[1]} for k, v in sorted(big.items())}}


def nfl_blocks(Y):
    """Ripetibilità e prova costanti contro ballerini."""
    TOP = {"QB": 24, "RB": 36, "WR": 48, "TE": 18}
    sel = {}
    for y in YEARS:
        for pos in POS4:
            L = sorted(((S.mean(v.values()), k) for k, v in Y[y].items() if k.endswith("|" + pos) and len(v) >= 10), reverse=True)[:TOP[pos]]
            for m, k in L:
                v = list(Y[y][k].values())
                sel[(y, k)] = {"m": m, "cv": S.stdev(v) / m, "b": sum(x >= 25 for x in v) / len(v), "v": v, "pos": pos}
    rep = {}
    for pos in POS4:
        P = [(o, sel[(y + 1, k)]) for (y, k), o in sel.items() if o["pos"] == pos and (y + 1, k) in sel]
        A = [o for o in sel.values() if o["pos"] == pos]
        rep[pos] = {"n": len(P), **{q: r1(corr([a[q] for a, _ in P], [b[q] for _, b in P])) for q in ("m", "cv", "b")},
                    "mb": r1(corr([o["m"] for o in A], [o["b"] for o in A])), "cvAvg": r1(S.mean(o["cv"] for o in A)),
                    "cloud": [[r1(o["m"], 1), r1(o["b"], 2)] for o in A]}
    # stessa media, oscillazione diversa: sei giocatori presi fra i più costanti o i più ballerini del ruolo
    rnd = random.Random(7)
    grp = {"steady": defaultdict(list), "wild": defaultdict(list)}
    for pos in POS4:
        A = sorted((o for o in sel.values() if o["pos"] == pos), key=lambda o: o["cv"])
        n = len(A) // 3
        grp["steady"][pos], grp["wild"][pos] = A[:n], A[-n:]
    shape = ["QB", "RB", "RB", "WR", "WR", "RB", "TE"]
    base_mu = 135.0
    res = {}
    for g, by in grp.items():
        tots = []
        for _ in range(9000):
            t = 0.0
            for pos in shape:
                o = rnd.choice(by[pos])
                t += rnd.choice(o["v"]) - o["m"]           # solo l'oscillazione: la media è uguale per tutti
            tots.append(t + rnd.gauss(0, 7))                # kicker e difesa
        res[g] = tots
    opp = [rnd.gauss(0, 24.7) for _ in range(9000)]
    out = {"sd": {g: r1(S.pstdev(v), 1) for g, v in res.items()}, "edge": []}
    for e in (-30, -20, -10, 0, 10, 20, 30):
        out["edge"].append([e] + [r1(sum(a + e > b for a, b in zip(res[g], opp)) / len(opp), 3) for g in ("steady", "wild")])
    return rep, out


def stars_block(Y):
    """Quanti fenomeni di una stagione lo sono anche quella dopo (almeno 8 partite in tutte e due)."""
    TOP = {"QB": 5, "RB": 10, "WR": 10, "TE": 4}
    rank = {}
    for y in YEARS:
        for pos in POS4:
            L = sorted(((S.mean(v.values()), k) for k, v in Y[y].items() if k.endswith("|" + pos) and len(v) >= 8), reverse=True)
            for i, (m, k) in enumerate(L):
                rank[(y, k)] = (i + 1, m)
    out, pairs = {}, []
    for pos, n in TOP.items():
        c = [0, 0, 0, 0]                          # di nuovo fra i primi, ancora titolare, sotto, assente
        d = []
        for (y, k), (r, m) in rank.items():
            if r > n or not k.endswith("|" + pos) or y == YEARS[-1]:
                continue
            nx = rank.get((y + 1, k))
            c[3 if nx is None else 0 if nx[0] <= n else 1 if nx[0] <= REPL[pos] * 2 else 2] += 1
            if nx:
                d.append(nx[1] - m)
                pairs.append([y, k.split("|")[0].title(), pos, r1(m, 1), r1(nx[1], 1)])
        out[pos] = {"top": n, "n": sum(c), "again": c[0], "start": c[1], "below": c[2], "gone": c[3], "d": r1(S.mean(d), 1)}
    return {"pos": out, "pairs": pairs}


# ---------------------------------------------------------------- draft
def adp_year(y):
    with open(os.path.join(RAW, "ffc", f"adp_{y}.json"), encoding="utf-8") as f:
        L = json.load(f)["players"]
    out = []
    for i, p in enumerate(sorted((p for p in L if p["position"] in POS4), key=lambda p: p["adp"])):
        out.append({"k": norm(p["name"]) + "|" + p["position"], "n": p["name"], "pos": p["position"], "adp": i + 1,
                    "sd": max(1.0, float(p.get("stdev") or 0))})
    c = defaultdict(int)
    for p in out:
        c[p["pos"]] += 1
        p["pr"] = c[p["pos"]]
    return out


def curves(Y, skip=None):
    """Punti a partita e partite attese per posizione di ADP nel ruolo, lisciate."""
    raw = defaultdict(lambda: defaultdict(list))
    for y in YEARS:
        if y == skip:
            continue
        for p in adp_year(y):
            v = Y[y].get(p["k"])
            if v and p["pr"] <= 60:
                raw[p["pos"]][p["pr"]].append(S.mean(v.values()))
    out = {}
    for pos in POS4:
        ks = sorted(raw[pos])
        X = [(math.log(k), x) for k in ks for x in raw[pos][k]]
        mx, my = S.mean(a for a, _ in X), S.mean(b for _, b in X)
        b = sum((a - mx) * (c - my) for a, c in X) / sum((a - mx) ** 2 for a, _ in X)
        out[pos] = (my - b * mx, b)
    return out


STRAT = {
    "market": "Segui l'ADP", "value": "Valore sul rimpiazzo", "rb2": "RB nei primi due giri", "wr2": "WR nei primi due giri",
    "hero": "Un RB subito, poi WR", "zero": "Nessun RB nei primi 3", "te2": "TE entro il 2° giro", "qb3": "QB entro il 3° giro",
    "qb8": "QB dopo l'8° giro", "te8": "TE dopo l'8° giro"}


def allowed(st, pos, rd, c):
    if st == "rb2" and rd <= 2:
        return pos == "RB"
    if st == "wr2" and rd <= 2:
        return pos == "WR"
    if st == "hero" and rd <= 4:
        return pos == ("RB" if rd == 1 else "WR")
    if st == "zero" and rd <= 3:
        return pos != "RB"
    if st == "te2" and rd == 2 and not c["TE"]:
        return pos == "TE"
    if st == "qb3" and rd == 3 and not c["QB"]:
        return pos == "QB"
    if st == "qb8" and rd <= 8:
        return pos != "QB"
    if st == "te8" and rd <= 8:
        return pos != "TE"
    return True


NEED = (("QB", 1), ("RB", 3), ("WR", 3), ("TE", 1))
CAP = {"QB": 2, "RB": 6, "WR": 6, "TE": 2}


def year_sim(y, Y):
    nfl, cur = Y[y], curves(Y, skip=y)              # la curva non vede mai la stagione provata
    P = adp_year(y)
    for p in P:
        a, b = cur[p["pos"]]
        p["e"] = max(3.0, a + b * math.log(p["pr"]))
        p["w"] = nfl.get(p["k"], {})
    rep = {pos: max(3.0, cur[pos][0] + cur[pos][1] * math.log(REPL[pos])) for pos in POS4}
    for p in P:
        p["v"] = p["e"] - rep[p["pos"]]
    W = range(1, 18 if y >= 2021 else 17)
    seen = {p["k"] for p in P}
    allp = P + [{"k": k, "pos": k.rsplit("|", 1)[1], "e": 4.0, "w": w} for k, w in nfl.items() if k not in seen]
    # stima prima della giornata: attesa del draft (vale 4 partite) più quello che ha fatto finora
    for p in allp:
        p["est"] = {}
        s, n = 0.0, 0
        for w in W:
            if w in p["w"]:
                p["est"][w] = (4 * p["e"] + s) / (4 + n)
                s += p["w"][w]
                n += 1
    freeL = {w: {pos: sorted(((p["est"][w], p["k"], p["w"][w]) for p in allp if p["pos"] == pos and w in p["est"]), reverse=True)[:70]
                 for pos in POS4} for w in W}

    def score(ros, taken):
        out = []
        for w in W:
            by = {}
            for pos in POS4:
                L = [(p["est"][w], p["w"][w]) for p in ros if p["pos"] == pos and w in p["est"]]
                k = 0
                for e, key, v in freeL[w][pos]:
                    if key not in taken:
                        k += 1
                        if k == 3:
                            L.append((e, v))
                            break
                by[pos] = sorted(L, reverse=True)
            t = sum(v for pos, n in (("QB", 1), ("RB", 2), ("WR", 2), ("TE", 1)) for _, v in by[pos][:n])
            fx = sorted(by["RB"][2:3] + by["WR"][2:3], reverse=True)
            out.append(t + (fx[0][1] if fx else 0))
        return out

    res = {}
    for st in STRAT:
        rows = []
        for slot in range(4):
            for sim in range(SIMS):
                rnd = random.Random(y * 1000 + slot * 100 + sim)      # stesso rumore per ogni strategia
                noisy = {}
                for t in range(4):
                    noisy[t] = {p["k"]: p["adp"] + rnd.gauss(0, max(1.5, p["sd"] * 0.6)) for p in P}
                left = list(P)
                R = [[] for _ in range(4)]
                C = [defaultdict(int) for _ in range(4)]
                for ov in range(52):                                  # 13 giri: gli ultimi due sono K e D/ST
                    rd, i = ov // 4 + 1, ov % 4
                    t = i if rd % 2 else 3 - i
                    c = C[t]
                    miss = sum(max(0, n - c[q]) for q, n in NEED)
                    tight = miss >= 13 - rd + 1
                    can = [p for p in left if (c[p["pos"]] < dict(NEED)[p["pos"]] if tight else c[p["pos"]] < CAP[p["pos"]]
                           and not (p["pos"] in ("QB", "TE") and c[p["pos"]] >= 1 and rd < 9))]
                    if t == slot and st != "market":
                        can2 = [p for p in can if allowed(st, p["pos"], rd, c)] or can
                        need = lambda p: 1.0 if c[p["pos"]] < {"QB": 1, "RB": 3, "WR": 3, "TE": 1}[p["pos"]] else 0.45
                        pk = max(can2, key=lambda p: (max(p["v"], 0.01) * need(p) if p["v"] > 0 else p["v"], -p["adp"]))
                    else:
                        pk = min(can, key=lambda p: noisy[t][p["k"]])
                    left.remove(pk)
                    R[t].append(pk)
                    c[pk["pos"]] += 1
                taken = {p["k"] for r in R for p in r}
                sc = [score(r, taken) for r in R]
                me = sc[slot]
                w = sum((me[j] > sc[o][j]) for o in range(4) if o != slot for j in range(len(me))) / (3 * len(me))
                rows.append((slot, S.mean(me), w, S.pstdev(me)))
        res[st] = {"pts": S.mean(r[1] for r in rows), "win": S.mean(r[2] for r in rows), "sd": S.mean(r[3] for r in rows),
                   "slot": [S.mean(r[2] for r in rows if r[0] == s) for s in range(4)]}
    return res


def strategy_block(Y):
    # una stagione per processo, quattro alla volta: niente semafori, che la sandbox di macOS vieta
    R = {}
    for i in range(0, len(YEARS), 4):
        ps = {y: subprocess.Popen([sys.executable, os.path.abspath(__file__), "--year", str(y)], stdout=subprocess.PIPE)
              for y in YEARS[i:i + 4]}
        for y, p in ps.items():
            out = p.communicate()[0]
            if p.returncode:
                raise RuntimeError(f"simulazione {y} fallita")
            R[y] = json.loads(out)
    out = []
    for st, lab in STRAT.items():
        wy = {y: R[y][st]["win"] for y in YEARS}
        diff = [wy[y] - R[y]["market"]["win"] for y in YEARS]
        out.append({"id": st, "label": lab, "win": r1(S.mean(wy.values()), 4), "pts": r1(S.mean(R[y][st]["pts"] for y in YEARS), 1),
                    "sd": r1(S.mean(R[y][st]["sd"] for y in YEARS), 1), "byYear": {str(y): r1(v, 3) for y, v in wy.items()},
                    "slot": [r1(S.mean(R[y][st]["slot"][s] for y in YEARS), 3) for s in range(4)],
                    "d": r1(S.mean(diff), 4), "se": r1(S.stdev(diff) / math.sqrt(len(diff)), 4), "better": sum(x > 0 for x in diff)})
    out.sort(key=lambda r: -r["win"])
    return {"rows": out, "sims": SIMS * 4, "years": YEARS}


def hits_block(Y):
    cur = curves(Y)
    zones = [(1, 8, "giri 1-2"), (9, 16, "giri 3-4"), (17, 28, "giri 5-7"), (29, 40, "giri 8-10"), (41, 60, "giri 11-15")]
    acc = defaultdict(list)
    for y in YEARS:
        rank = {}
        for pos in POS4:
            L = sorted(((sum(v.values()), k) for k, v in Y[y].items() if k.endswith("|" + pos)), reverse=True)
            for i, (t, k) in enumerate(L):
                rank[k] = i + 1
        need = {"QB": 4, "RB": 10, "WR": 10, "TE": 4}
        for p in adp_year(y):
            z = next((l for a, b, l in zones if a <= p["adp"] <= b), None)
            if not z:
                continue
            v = Y[y].get(p["k"], {})
            acc[(p["pos"], z)].append((sum(v.values()), rank.get(p["k"], 999) <= need[p["pos"]], len(v) < 10, S.mean(v.values()) if v else 0))
    rows = [{"pos": pos, "z": z, "n": len(L), "ppg": r1(S.mean(x[3] for x in L), 1), "hit": r1(S.mean(x[1] for x in L), 2),
             "out": r1(S.mean(x[2] for x in L), 2)} for (pos, z), L in acc.items() if len(L) >= 4]
    return {"zones": [z[2] for z in zones], "rows": rows, "curve": {p: [r1(a, 2), r1(b, 2)] for p, (a, b) in cur.items()}}


def errors_block(Y, G):
    left = defaultdict(lambda: {"left": 0.0, "act": 0.0, "g": 0, "lost": 0, "worst": []})
    for y, w, a, b in G:
        for me, op in ((a, b), (b, a)):
            act = sum(s[1] for s in me["st"])
            best = best_lineup([(s[0], s[1]) for s in me["st"] + me["be"]])
            o = left[(y, me["t"])]
            o["left"] += max(0, best - act)
            o["act"] += act
            o["g"] += 1
            if me["tot"] < op["tot"] and me["tot"] + best - act > op["tot"]:
                o["lost"] += 1
    # resa delle scelte: punti della stagione contro la curva lisciata per numero di scelta
    P = []
    for y in YEARS:
        with open(os.path.join(VENDOR, "drafts", f"draft_data_{y}.json"), encoding="utf-8") as f:
            d = json.load(f)
        for tn, picks in d["teams"].items():
            for p in picks:
                if p["position"] not in POS4:
                    continue
                v = Y[y].get(norm(p["name"]) + "|" + p["position"])
                P.append({"y": y, "t": OWNER.get(tn), "p": p["pick"], "n": p["name"], "pos": p["position"],
                          "pts": sum(v.values()) if v else 0.0, "g": len(v) if v else 0})
    X = [(math.log(p["p"]), p["pts"]) for p in P]
    mx, my = S.mean(a for a, _ in X), S.mean(b for _, b in X)
    b_ = sum((a - mx) * (c - my) for a, c in X) / sum((a - mx) ** 2 for a, _ in X)
    a_ = my - b_ * mx
    for p in P:
        p["res"] = p["pts"] - (a_ + b_ * math.log(p["p"]))
    dr = defaultdict(float)
    kind = defaultdict(lambda: defaultdict(list))
    for p in P:
        dr[(p["y"], p["t"])] += p["res"]
        z = "1-3" if p["p"] <= 12 else "4-7" if p["p"] <= 28 else "8-15"
        kind[p["t"]][p["pos"] + "|" + z].append(p["res"])
    out = {"seasons": [{"y": y, "t": t, "left": r1(o["left"] / o["g"], 1), "eff": r1(o["act"] / (o["act"] + o["left"]), 3),
                        "lost": o["lost"], "g": o["g"], "draft": r1(dr.get((y, t), 0), 0)} for (y, t), o in sorted(left.items())],
           "kind": {str(t): {k: [r1(S.mean(v), 0), len(v)] for k, v in m.items()} for t, m in kind.items() if t},
           "fit": [r1(a_, 1), r1(b_, 1)],
           "picks": [[p["y"], p["t"], p["p"], p["n"], p["pos"], round(p["pts"]), round(p["res"]), p["g"]] for p in P if p["t"]]}
    return out


def build():
    try:
        with open(CACHE, encoding="utf-8") as f:
            c = json.load(f)
        if c.get("version") == VERSION:
            return c
    except (OSError, ValueError):
        pass
    Y = {y: nfl_year(y) for y in YEARS}
    G = league_games()
    rep, steady = nfl_blocks(Y)
    c = {"version": VERSION, "years": YEARS, "wins": wins_block(G), "repeat": rep, "steady": steady, "stars": stars_block(Y),
         "strategy": strategy_block(Y), "hits": hits_block(Y), "errors": errors_block(Y, G)}
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, separators=(",", ":"))
    return c


if __name__ == "__main__":
    if "--year" in sys.argv:
        print(json.dumps(year_sim(int(sys.argv[-1]), {y: nfl_year(y) for y in YEARS})))
        sys.exit(0)
    if "--force" in sys.argv and os.path.exists(CACHE):
        os.remove(CACHE)
    r = build()
    w = r["wins"]
    print({k: v for k, v in w.items() if k != "seasons"})
    print({k: {a: b for a, b in v.items() if a != "cloud"} for k, v in r["repeat"].items()})
    print(r["steady"], r["stars"]["pos"])
    for s in r["strategy"]["rows"]:
        print(f"{s['label']:26} vince {s['win']:.3f}  Δ {s['d']:+.3f} ±{s['se']:.3f}  meglio {s['better']}/7  punti {s['pts']}  slot {s['slot']}")
    for h in sorted(r["hits"]["rows"], key=lambda h: (h["pos"], r["hits"]["zones"].index(h["z"]))):
        print(h)
    print([s for s in r["errors"]["seasons"] if s["t"] == 3])
    print(r["errors"]["kind"]["3"], {t: sum(1 for p in r["errors"]["picks"] if p[1] == t and p[7] == 0) for t in (1, 2, 3, 4)})
