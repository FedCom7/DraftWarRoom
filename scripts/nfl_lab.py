#!/usr/bin/env python3
"""Laboratorio NFL: tutte le metriche di squadra e di giocatore utili al fantasy.

Legge il play-by-play nflverse e lo incrocia con:
  - FTN charting (play action, screen, prima lettura, target prendibili, blitz, box);
  - PFR advanced (yard prima e dopo il contatto, placcaggi rotti, pressioni);
  - ffopportunity (punti fantasy attesi da ogni occasione, "xFP").

Conta tutto per giocatore/squadra e giornata, poi calcola i tassi su qualunque gruppo di
giornate: stagione, ultime 4, o "le 5 partite prima della giornata w". L'ultimo serve a
`predict()`, che misura quali metriche anticipano davvero i punti e quali no.

Esce in data/build/console.json come `lab`. Solo libreria standard: gira anche nell'Action.
"""
import math, os, statistics
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
SK = ("QB", "RB", "WR", "TE")
ALL = "QRWT"          # iniziali dei ruoli a cui si applica una metrica

# chiave, etichetta, gruppo, ruoli, formato (1/2/3 decimali, % quota), verso (1 alto è bene, -1 basso, 0 neutro), spiegazione
PM = [
    ("ppg", "Punti/g", "Valore", ALL, "1", 1, "Punti PPR a partita, solo partite giocate."),
    ("xfp", "Punti attesi/g (xFP)", "Valore", ALL, "1", 1, "Punti che un giocatore medio farebbe con le sue stesse occasioni (zona del campo, profondità, down). Misura il ruolo, senza la fortuna."),
    ("fpoe", "Sopra gli attesi/g", "Valore", ALL, "1", 0, "Punti fatti meno punti attesi. Molto alto: di solito scende. Molto basso: di solito risale."),
    ("xtd", "TD attesi/g", "Valore", ALL, "2", 1, "Touchdown attesi dalle sue occasioni."),
    ("tdoe", "TD oltre gli attesi", "Valore", ALL, "1", 0, "TD segnati meno TD attesi, in totale. È la parte che si ripete meno."),
    ("opp", "Opportunità/g", "Volume", "RWT", "1", 1, "Target più corse a partita."),
    ("hvt", "Tocchi di valore/g", "Volume", "R", "1", 1, "Target più corse dentro le 10 yard: le occasioni che fanno punti per un RB."),
    ("snap", "Snap", "Volume", ALL, "%", 1, "Quota degli snap d'attacco."),
    ("tgt", "Target/g", "Volume", "RWT", "1", 1, "Target a partita."),
    ("tsh", "Quota target", "Volume", "RWT", "%", 1, "Suoi target sui target della squadra, nelle partite che ha giocato."),
    ("ash", "Quota air yards", "Volume", "WT", "%", 1, "Sue yard aeree sul totale della squadra."),
    ("wopr", "WOPR", "Volume", "WT", "2", 1, "1,5 × quota target + 0,7 × quota air yards."),
    ("frs", "Quota prime letture", "Volume", "RWT", "%", 1, "Quante delle prime letture del QB sono per lui: dice chi è il primo pensiero dell'attacco (FTN)."),
    ("tps", "Target per 10 snap", "Volume", "RWT", "2", 1, "Target ogni 10 snap: chi viene cercato quando è in campo. Se è alto con pochi snap, un ruolo più grande vale molto."),
    ("car", "Corse/g", "Volume", "QR", "1", 1, "Corse a partita."),
    ("csh", "Quota corse", "Volume", "R", "%", 1, "Sue corse sulle corse della squadra."),
    ("rzo", "Occasioni red zone/g", "Zona punti", "QRWT", "1", 1, "Target e corse dentro le 20."),
    ("i10", "Occasioni dentro le 10/g", "Zona punti", "QRWT", "1", 1, "Target e corse dentro le 10."),
    ("i5s", "Quota corse dentro le 5", "Zona punti", "QR", "%", 1, "Chi porta palla sulla linea di porta."),
    ("ezt", "Target in end zone/g", "Zona punti", "RWT", "2", 1, "Lanci diretti in end zone."),
    ("ezs", "Quota target in end zone", "Zona punti", "WT", "%", 1, "Sua parte dei lanci in end zone della squadra."),
    ("adot", "Profondità media (aDOT)", "Ricezione", "RWT", "1", 0, "Yard aeree per target. Bassa: volume e costanza. Alta: pochi colpi, grandi."),
    ("dps", "Quota target profondi", "Ricezione", "WT", "%", 0, "Target a 20 o più yard."),
    ("ypt", "Yard per target", "Ricezione", "RWT", "1", 1, "Yard ricevute per target."),
    ("yps", "Yard per 10 snap", "Ricezione", "RWT", "1", 1, "Yard ricevute ogni 10 snap: la misura disponibile più vicina alle yard per route."),
    ("ctb", "Target prendibili", "Ricezione", "RWT", "%", 1, "Quota di lanci prendibili (FTN): misura la qualità del QB verso di lui."),
    ("cr", "Presi sui prendibili", "Ricezione", "RWT", "%", 1, "Ricezioni sui lanci prendibili."),
    ("drp", "Drop", "Ricezione", "RWT", "%", -1, "Drop sui lanci prendibili."),
    ("cnt", "Target contesi", "Ricezione", "WT", "%", -1, "Quota di target contesi: alta vuol dire poca separazione."),
    ("yac", "YAC per ricezione", "Ricezione", "RWT", "1", 1, "Yard dopo la ricezione."),
    ("yoe", "YAC oltre gli attesi", "Ricezione", "RWT", "1", 1, "YAC meno quello atteso per quel tipo di ricezione."),
    ("epat", "EPA per target", "Ricezione", "RWT", "2", 1, "Valore aggiunto alla squadra per ogni target."),
    ("pas", "Target da play action", "Ricezione", "WT", "%", 0, "Quota di target arrivati su play action."),
    ("scs", "Target da screen", "Ricezione", "RWT", "%", 0, "Quota di target su screen: volume facile, non dipende dalla copertura."),
    ("ypc", "Yard a corsa", "Corsa", "QR", "1", 1, "Yard per corsa."),
    ("ybc", "Yard prima del contatto", "Corsa", "R", "1", 1, "Yard per corsa prima del contatto (PFR): dipende dalla linea."),
    ("ycc", "Yard dopo il contatto", "Corsa", "R", "1", 1, "Yard per corsa dopo il contatto (PFR): dipende dal giocatore."),
    ("btk", "Placcaggi rotti ogni 10 corse", "Corsa", "R", "1", 1, "Placcaggi rotti (PFR)."),
    ("stf", "Corse fermate", "Corsa", "R", "%", -1, "Corse da zero yard o meno."),
    ("exr", "Corse da 10+", "Corsa", "R", "%", 1, "Quota di corse da almeno 10 yard."),
    ("sur", "Corse riuscite", "Corsa", "R", "%", 1, "Corse che migliorano la situazione dell'attacco."),
    ("epar", "EPA per corsa", "Corsa", "QR", "2", 1, "Valore aggiunto per corsa."),
    ("box", "Contro box pesante", "Corsa", "R", "%", -1, "Corse contro 8 o più uomini vicini alla linea (FTN)."),
    ("db", "Dropback/g", "QB", "Q", "1", 1, "Volte in cui la squadra prova il lancio con lui."),
    ("epad", "EPA per dropback", "QB", "Q", "2", 1, "Valore aggiunto per ogni tentativo di lancio, sack compresi."),
    ("cpoe", "CPOE", "QB", "Q", "1", 1, "Completi oltre gli attesi, in punti percentuali."),
    ("qdot", "Profondità dei lanci", "QB", "Q", "1", 0, "Yard aeree per lancio."),
    ("qdp", "Lanci profondi", "QB", "Q", "%", 1, "Lanci a 20 o più yard."),
    ("qpa", "Uso del play action", "QB", "Q", "%", 1, "Dropback con play action (FTN)."),
    ("qbl", "EPA contro il blitz", "QB", "Q", "2", 1, "EPA per dropback contro almeno 5 uomini in pressione (FTN)."),
    ("prs", "Sotto pressione", "QB", "Q", "%", -1, "Dropback sotto pressione (PFR)."),
    ("bad", "Lanci sbagliati", "QB", "Q", "%", -1, "Lanci fuori bersaglio (PFR)."),
    ("twp", "Lanci da intercetto", "QB", "Q", "%", -1, "Lanci che meritavano l'intercetto (FTN): dice se gli intercetti saliranno."),
    ("sck", "Sack per dropback", "QB", "Q", "%", -1, "Quota di dropback finiti in sack."),
    ("ryg", "Yard di corsa/g", "QB", "Q", "1", 1, "Yard di corsa a partita: è il pavimento di un QB."),
    ("flo", "Pavimento", "Costanza", ALL, "1", 1, "20° percentile dei suoi punteggi."),
    ("cei", "Tetto", "Costanza", ALL, "1", 1, "80° percentile dei suoi punteggi."),
    ("cv", "Oscillazione", "Costanza", ALL, "%", -1, "Deviazione standard divisa per la media: bassa è un giocatore costante."),
]
# metriche di squadra: valgono per l'attacco (o) e, viste da chi le subisce, per la difesa (d)
TM = [
    ("ppd", "Punti per drive", "Efficienza", "2", 1, "Punti dell'attacco per ogni possesso."),
    ("epa", "EPA per giocata", "Efficienza", "3", 1, "Quanto ogni azione avvicina al punto."),
    ("epap", "EPA sui lanci", "Efficienza", "3", 1, "EPA per dropback."),
    ("epar", "EPA sulle corse", "Efficienza", "3", 1, "EPA per corsa."),
    ("suc", "Giocate riuscite", "Efficienza", "%", 1, "Quota di giocate con EPA positivo."),
    ("d3", "Terzi down convertiti", "Efficienza", "%", 1, "Terzi down chiusi."),
    ("pls", "Giocate/g", "Ritmo e scelte", "1", 1, "Lanci e corse a partita: più giocate, più occasioni per tutti."),
    ("sec", "Secondi per giocata", "Ritmo e scelte", "1", -1, "Tempo fra uno snap e l'altro a partita in equilibrio: meno è più veloce."),
    ("nh", "Senza huddle", "Ritmo e scelte", "%", 0, "Giocate senza huddle."),
    ("pr", "Lanci in equilibrio", "Ritmo e scelte", "%", 0, "Quota di lanci a partita in equilibrio."),
    ("proe", "Lanci oltre gli attesi (PROE)", "Ritmo e scelte", "1", 0, "Quanto la squadra lancia più (o meno) di quanto farebbe la media nella stessa situazione. Sopra zero aiuta WR, TE e QB."),
    ("pa", "Play action", "Ritmo e scelte", "%", 0, "Quota di dropback con play action (FTN)."),
    ("mot", "Movimento prima dello snap", "Ritmo e scelte", "%", 0, "Giocate con motion (FTN)."),
    ("ypa", "Yard per lancio", "Gioco aereo", "1", 1, "Yard nette per dropback."),
    ("adot", "Profondità dei lanci", "Gioco aereo", "1", 0, "Yard aeree per lancio."),
    ("deep", "Lanci profondi", "Gioco aereo", "%", 0, "Lanci a 20 o più yard."),
    ("yds", "Yard per target corto", "Gioco aereo", "1", 1, "Yard per target sotto le 10 yard."),
    ("ydd", "Yard per target profondo", "Gioco aereo", "1", 1, "Yard per target a 20 o più yard."),
    ("exp", "Lanci da 20+", "Gioco aereo", "%", 1, "Dropback da almeno 20 yard."),
    ("ypc", "Yard a corsa", "Gioco a terra", "1", 1, "Yard per corsa dei running back e degli altri."),
    ("ybc", "Yard prima del contatto", "Gioco a terra", "1", 1, "Yard prima del contatto per corsa (PFR): qualità della linea, o debolezza del fronte difensivo."),
    ("stf", "Corse fermate", "Gioco a terra", "%", -1, "Corse da zero yard o meno."),
    ("exr", "Corse da 10+", "Gioco a terra", "%", 1, "Corse da almeno 10 yard."),
    ("rzt", "Viaggi in red zone/g", "Zona punti", "1", 1, "Possessi arrivati dentro le 20."),
    ("rztd", "TD in red zone", "Zona punti", "%", 1, "Viaggi in red zone chiusi col touchdown."),
    ("rzp", "Lanci in red zone", "Zona punti", "%", 0, "Quota di lanci dentro le 20: alta aiuta WR e TE, bassa aiuta i RB."),
    ("i5", "Corse dentro le 5/g", "Zona punti", "2", 1, "Occasioni da un metro per i running back."),
    ("ezt", "Target in end zone/g", "Zona punti", "1", 1, "Lanci diretti in end zone."),
    ("fga", "Field goal tentati/g", "Zona punti", "1", 1, "Calci tentati: è il volume di un kicker."),
    ("prs", "Pressione sul QB", "Linea e pressione", "%", -1, "Dropback sotto pressione (PFR)."),
    ("sck", "Sack per dropback", "Linea e pressione", "%", -1, "Dropback finiti in sack: occasione per la D/ST avversaria."),
    ("blz", "Blitz affrontati", "Linea e pressione", "%", 0, "Dropback con almeno 5 uomini in pressione (FTN)."),
    ("to", "Palle perse/g", "Linea e pressione", "2", -1, "Intercetti e fumble persi."),
    ("twp", "Lanci da intercetto", "Linea e pressione", "%", -1, "Lanci che meritavano l'intercetto (FTN)."),
    ("tsw", "Target ai WR", "Distribuzione", "%", 0, "Quota dei target ai wide receiver."),
    ("tst", "Target ai TE", "Distribuzione", "%", 0, "Quota dei target ai tight end."),
    ("tsr", "Target ai RB", "Distribuzione", "%", 0, "Quota dei target ai running back."),
]
SPOTS = ("QB", "RB", "WR", "TE", "WR1", "WR2", "WR3", "RBr", "RBp")


def fl(r, k):
    v = r.get(k)
    if v in (None, "", "NA"):
        return None
    try:
        return float(v)
    except ValueError:
        return None


def is1(r, k):
    return r.get(k) in ("1", "1.0", "TRUE")


def rd(v, d=3):
    return None if v is None or (isinstance(v, float) and not math.isfinite(v)) else round(v, d)


def div(a, b, m=1.0, least=1):
    return a * m / b if b and b >= least else None


def pctl(v, p):
    v = sorted(v)
    i = (len(v) - 1) * p
    lo = int(i)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (i - lo)


def corr(x, y):
    n = len(x)
    if n < 40:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sx, sy = math.sqrt(sum((a - mx) ** 2 for a in x)), math.sqrt(sum((b - my) ** 2 for b in y))
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy) if sx and sy else None


class Lab:
    def __init__(self, season, pool, weekly, ids, rows, ab):
        self.season, self.weekly, self.ab, self.rows = season, weekly, ab, rows
        self.pl = {p["gsis"]: p for p in pool if p.get("gsis") and p["pos"] in SK}
        self.P = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))    # gsis -> giornata -> conteggi
        self.O = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))    # squadra in attacco
        self.D = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))    # squadra in difesa
        self.team_of = defaultdict(dict)                                          # gsis -> giornata -> squadra
        self.pos = {}
        self.allowed = defaultdict(dict)                                          # (difesa, giornata) -> posto -> punti
        self.opp = defaultdict(dict)
        self.src = {}
        self.pfr = {v["pfr"]: v["gsis"] for v in ids.values() if v.get("pfr") and v.get("gsis")}

    def file(self, name):
        p = os.path.join(RAW, "nflverse", name)
        ok = os.path.exists(p)
        self.src[name.split("_2")[0]] = ok
        return self.rows(p) if ok else []

    # ------------------------------------------------------------ lettura
    def load(self):
        y, ab = self.season, self.ab
        self.games = {}
        for g in self.rows(os.path.join(RAW, "nflverse", "games.csv")):
            if g["season"] == str(y) and g.get("game_type") == "REG":
                h, a, w = ab(g["home_team"]), ab(g["away_team"]), int(g["week"])
                sp, tot = fl(g, "spread_line"), fl(g, "total_line")
                roof = g.get("roof") in ("dome", "closed")
                for me, ot, home in ((h, a, 1), (a, h, 0)):
                    s = None if sp is None else (sp if home else -sp)          # positivo: favorita
                    self.games[(me, w)] = {"opp": ot, "home": home, "fav": s, "roof": roof,
                                           "imp": None if s is None or tot is None else tot / 2 + s / 2}
        ftn = {(r["nflverse_game_id"], r["nflverse_play_id"]): r for r in self.file(f"ftn_charting_{y}.csv")}
        for r in self.file(f"stats_player_week_{y}.csv"):
            if r.get("season_type") not in (None, "", "REG"):
                continue
            g, w = r["player_id"], int(r["week"])
            t, o = ab(r.get("team") or r.get("recent_team") or ""), ab(r.get("opponent_team") or "")
            self.team_of[g][w] = t
            self.pos[g] = r.get("position")
            self.opp[t][w] = o
            c = self.P[g][w]
            c["ppr"] = fl(r, "fantasy_points_ppr") or 0
            c["stat"] = 1
            c["_t"], c["_c"] = fl(r, "targets") or 0, fl(r, "carries") or 0
            c["_rp"] = 0.1 * (fl(r, "rushing_yards") or 0) + 6 * (fl(r, "rushing_tds") or 0)
        for r in self.file(f"snap_counts_{y}.csv"):
            if r.get("game_type") not in (None, "", "REG"):
                continue
            g = self.pfr.get(r.get("pfr_player_id"))
            n = fl(r, "offense_snaps")
            if g and n:
                w = int(r["week"])
                self.team_of[g].setdefault(w, ab(r["team"]))
                self.P[g][w]["sn"], self.P[g][w]["sp"] = n, fl(r, "offense_pct") or 0
        self.plays(ftn)
        for r in self.file(f"ep_weekly_{y}.csv"):
            g = r.get("player_id")
            if not g or g == "NA":
                continue
            c = self.P[g][int(float(r["week"]))]
            c["xfp"] += fl(r, "total_fantasy_points_exp") or 0
            c["efp"] += fl(r, "total_fantasy_points") or 0
            c["xtd"] += fl(r, "total_touchdown_exp") or 0
            c["td"] += fl(r, "total_touchdown") or 0
            c["ep"] = 1
        for r in self.file(f"pfr_rush_{y}.csv"):
            if r.get("game_type") != "REG":
                continue
            g, w, t, o = self.pfr.get(r["pfr_player_id"]), int(r["week"]), ab(r["team"]), ab(r["opponent"])
            n, b, a, k = (fl(r, x) or 0 for x in ("carries", "rushing_yards_before_contact", "rushing_yards_after_contact", "rushing_broken_tackles"))
            for c in ([self.P[g][w]] if g else []) + [self.O[t][w], self.D[o][w]]:
                c["pc"] += n; c["ybc"] += b; c["yco"] += a; c["btk"] += k
        for r in self.file(f"pfr_pass_{y}.csv"):
            if r.get("game_type") != "REG":
                continue
            g, w, t, o = self.pfr.get(r["pfr_player_id"]), int(r["week"]), ab(r["team"]), ab(r["opponent"])
            pr, bad = fl(r, "times_pressured") or 0, fl(r, "passing_bad_throws") or 0
            for c in ([self.P[g][w]] if g else []) + [self.O[t][w], self.D[o][w]]:
                c["prs"] += pr; c["bad"] += bad; c["pfp"] = 1
        self.spots()
        self.last = max((w for t in self.O.values() for w in t), default=0)

    def plays(self, ftn):
        ab, prev, drives = self.ab, None, {}
        for r in self.file(f"pbp_{self.season}.csv.gz"):
            if r.get("season_type") != "REG" or not r.get("posteam"):
                continue
            w, t, d = int(r["week"]), ab(r["posteam"]), ab(r["defteam"])
            O, D = self.O[t][w], self.D[d][w]
            both = (O, D)
            yl = fl(r, "yardline_100")
            fd = (r["game_id"], r.get("fixed_drive"))
            if r.get("play_type") == "field_goal":
                for c in both:
                    c["fga"] += 1
            if is1(r, "fumble_lost") or is1(r, "interception"):
                for c in both:
                    c["to"] += 1
            if r.get("play_type") not in ("pass", "run") or is1(r, "two_point_attempt") or r.get("epa") in ("", "NA", None):
                prev = None
                continue
            if fd not in drives:
                drives[fd] = [t, d, w, r.get("fixed_drive_result"), False]
            if yl is not None and yl <= 20:
                drives[fd][4] = True
            f = ftn.get((r["game_id"], r["play_id"])) or {}
            epa, wp = fl(r, "epa") or 0, fl(r, "wp") or 0.5
            ps, yds = is1(r, "pass"), fl(r, "yards_gained") or 0
            suc = 1 if epa > 0 else 0
            neutral = 0.2 <= wp <= 0.8 and (fl(r, "half_seconds_remaining") or 0) > 120
            gs = fl(r, "game_seconds_remaining")
            for c in both:
                c["pl"] += 1; c["epa"] += epa; c["suc"] += suc
                c["nh"] += is1(r, "no_huddle"); c["f"] += bool(f); c["mot"] += is1(f, "is_motion")
                if neutral:
                    c["npl"] += 1; c["nps"] += ps
                if fl(r, "pass_oe") is not None:
                    c["poe"] += fl(r, "pass_oe"); c["poen"] += 1
                if neutral and prev and prev[0] == fd and gs is not None and 0 < prev[1] - gs < 60:
                    c["sec"] += prev[1] - gs; c["secn"] += 1
                if r.get("down") in ("3", "3.0"):
                    c["d3"] += 1; c["d3c"] += is1(r, "third_down_converted")
                if yl is not None and yl <= 20:
                    c["rzpl"] += 1; c["rzps"] += ps
            prev = (fd, gs)
            if ps:
                self.a_pass(r, f, w, both, epa, suc, yds, yl)
            else:
                self.a_run(r, f, w, both, epa, suc, yds, yl)
        pts = {"Touchdown": 7, "Field goal": 3}
        for t, d, w, res, rz in drives.values():
            for c in (self.O[t][w], self.D[d][w]):
                c["dr"] += 1; c["drp"] += pts.get(res, 0)
                if rz:
                    c["rzt"] += 1; c["rztd"] += res == "Touchdown"

    def a_pass(self, r, f, w, both, epa, suc, yds, yl):
        air = fl(r, "air_yards")
        sack, scr = is1(r, "sack"), is1(r, "qb_scramble")
        thr = not sack and not scr
        blz, pa, twp = (fl(f, "n_pass_rushers") or 0) >= 5, is1(f, "is_play_action"), is1(f, "is_interception_worthy")
        qb = r.get("passer_player_id") if not scr else r.get("rusher_player_id")
        cs = list(both) + ([self.P[qb][w]] if qb and qb != "NA" else [])
        for c in cs:
            c["db"] += 1; c["dbe"] += epa; c["dby"] += yds; c["sck"] += sack; c["fdb"] += bool(f)
            c["pa"] += pa; c["blz"] += blz; c["blze"] += epa if blz else 0; c["twp"] += twp
            c["exp"] += yds >= 20
            if thr and air is not None:
                c["at"] += 1; c["atair"] += air; c["atd"] += air >= 20
            if fl(r, "cpoe") is not None:
                c["cpoe"] += fl(r, "cpoe"); c["cpn"] += 1
        if scr:
            if qb and qb != "NA":
                c = self.P[qb][w]
                c["car"] += 1; c["ry"] += yds; c["scr"] += 1
                if yl is not None:
                    c["rz"] += yl <= 20; c["i10"] += yl <= 10
            return
        g = r.get("receiver_player_id")
        if not g or g == "NA" or not thr:
            return
        read, ez = f.get("read_thrown"), air is not None and yl is not None and air >= yl
        pos = self.pos.get(g)
        for c in both + (self.P[g][w],):
            c["tg"] += 1; c["ty"] += yds; c["te"] += epa; c["tn"] += air is not None
            c["ta"] += air or 0; c["rc"] += is1(r, "complete_pass"); c["ez"] += ez
            c["fr"] += read == "1"
            if air is not None:
                k = "dp" if air >= 20 else "sh" if air < 10 else "md"
                c[k] += 1; c[k + "y"] += yds
            if yl is not None:
                c["rz"] += yl <= 20; c["i10"] += yl <= 10
            if f:
                c["ft"] += 1; c["ctb"] += is1(f, "is_catchable_ball"); c["drp"] += is1(f, "is_drop")
                c["cnt"] += is1(f, "is_contested_ball"); c["tpa"] += pa; c["tsc"] += is1(f, "is_screen_pass")
            if is1(r, "complete_pass"):
                ya, xy = fl(r, "yards_after_catch"), fl(r, "xyac_mean_yardage")
                c["yac"] += ya or 0
                if ya is not None and xy is not None:
                    c["yoe"] += ya - xy; c["yon"] += 1
        for c in both:
            c["tg" + (pos or "?")] += 1

    def a_run(self, r, f, w, both, epa, suc, yds, yl):
        g = r.get("rusher_player_id")
        box = fl(f, "n_defense_box") or 0
        for c in list(both) + ([self.P[g][w]] if g and g != "NA" else []):
            c["car"] += 1; c["dcar"] += 1; c["ry"] += yds; c["re"] += epa; c["rs"] += suc
            c["stf"] += yds <= 0; c["exr"] += yds >= 10
            if box:
                c["bx"] += 1; c["bx8"] += box >= 8
            if yl is not None:
                c["rz"] += yl <= 20; c["i10"] += yl <= 10; c["i10c"] += yl <= 10; c["i5"] += yl <= 5

    def spots(self):
        """Punti concessi da ogni difesa, posto per posto: il WR1 non è 'un WR'."""
        per = defaultdict(list)
        avg = {}
        for g, wks in self.P.items():
            t = [c["_t"] for c in wks.values() if c.get("stat")]
            if t:
                avg[g] = sum(t) / len(t)
        for g, wks in self.P.items():
            for w, c in wks.items():
                if c.get("stat") and self.pos.get(g) in SK:
                    per[(self.team_of[g].get(w), w)].append((g, c))
        for (t, w), l in per.items():
            o = self.opp[t].get(w)
            if not o:
                continue
            e = {k: 0.0 for k in SPOTS}
            wr = sorted((x for x in l if self.pos[x[0]] == "WR"), key=lambda x: -avg.get(x[0], 0))
            for g, c in l:
                e[self.pos[g]] += c["ppr"]
                if self.pos[g] == "RB":
                    e["RBr"] += c["_rp"]; e["RBp"] += c["ppr"] - c["_rp"]
            for i, (g, c) in enumerate(wr):
                e["WR1" if i == 0 else "WR2" if i == 1 else "WR3"] += c["ppr"]
            self.allowed[(o, w)] = {"by": t, **e}

    # ------------------------------------------------------------ tassi
    def weeks_of(self, g):
        """Giornate giocate davvero: almeno uno snap o un'occasione."""
        return sorted(w for w, c in self.P[g].items()
                      if c.get("sn", 0) > 0 or c.get("tg", 0) + c.get("car", 0) + c.get("db", 0) > 0)

    @staticmethod
    def add(cs):
        s = defaultdict(float)
        for c in cs:
            for k, v in c.items():
                s[k] += v
        return s

    def rates(self, g, weeks):
        if not weeks:
            return {}
        n = len(weeks)
        s = self.add(self.P[g][w] for w in weeks)
        T = self.add(self.O[self.team_of[g].get(w)][w] for w in weeks if self.team_of[g].get(w))
        pp = [self.P[g][w].get("ppr", 0) for w in weeks]
        m = statistics.mean(pp)
        ep = sum(1 for w in weeks if self.P[g][w].get("ep"))
        tsh, ash = div(s["tg"], T["tg"]), div(s["ta"], T["ta"])
        sn = s["sn"]
        db = s["db"]
        q = self.pos.get(g) == "QB"
        return {
            "ppg": m, "xfp": div(s["xfp"], n) if ep else None, "fpoe": div(s["efp"] - s["xfp"], n) if ep else None,
            "xtd": div(s["xtd"], n) if ep else None, "tdoe": s["td"] - s["xtd"] if ep else None,
            "opp": (s["tg"] + s["car"]) / n, "hvt": (s["tg"] + s["i10c"]) / n,
            "snap": div(s["sp"], sum(1 for w in weeks if self.P[g][w].get("sn"))),
            "tgt": s["tg"] / n, "tsh": tsh, "ash": ash, "wopr": None if tsh is None or ash is None else 1.5 * tsh + 0.7 * ash,
            "frs": div(s["fr"], T["fr"]), "tps": div(s["tg"], sn, 10, 30), "car": s["car"] / n, "csh": div(s["dcar"], T["car"]),
            "rzo": s["rz"] / n, "i10": s["i10"] / n, "i5s": div(s["i5"], T["i5"], 1, 2), "ezt": s["ez"] / n, "ezs": div(s["ez"], T["ez"], 1, 3),
            "adot": div(s["ta"], s["tn"], 1, 5), "dps": div(s["dp"], s["tn"], 1, 5), "ypt": div(s["ty"], s["tg"], 1, 5),
            "yps": div(s["ty"], sn, 10, 30), "ctb": div(s["ctb"], s["ft"], 1, 8), "cr": div(s["rc"], s["ctb"], 1, 8),
            "drp": div(s["drp"], s["ctb"], 1, 8), "cnt": div(s["cnt"], s["ft"], 1, 8), "yac": div(s["yac"], s["rc"], 1, 5),
            "yoe": div(s["yoe"], s["yon"], 1, 5), "epat": div(s["te"], s["tg"], 1, 8), "pas": div(s["tpa"], s["ft"], 1, 8),
            "scs": div(s["tsc"], s["ft"], 1, 8),
            "ypc": div(s["ry"], s["car"], 1, 8), "ybc": div(s["ybc"], s["pc"], 1, 8), "ycc": div(s["yco"], s["pc"], 1, 8),
            "btk": div(s["btk"], s["pc"], 10, 8), "stf": div(s["stf"], s["dcar"], 1, 10), "exr": div(s["exr"], s["dcar"], 1, 10),
            "sur": div(s["rs"], s["dcar"], 1, 10), "epar": div(s["re"], s["dcar"], 1, 8), "box": div(s["bx8"], s["bx"], 1, 10),
            "db": db / n if q else None, "epad": div(s["dbe"], db, 1, 20), "cpoe": div(s["cpoe"], s["cpn"], 1, 20),
            "qdot": div(s["atair"], s["at"], 1, 20), "qdp": div(s["atd"], s["at"], 1, 20), "qpa": div(s["pa"], s["fdb"], 1, 20),
            "qbl": div(s["blze"], s["blz"], 1, 10), "prs": div(s["prs"], db, 1, 20), "bad": div(s["bad"], s["at"], 1, 20),
            "twp": div(s["twp"], s["fdb"], 1, 20), "sck": div(s["sck"], db, 1, 20), "ryg": s["ry"] / n if q else None,
            "flo": pctl(pp, 0.2) if n >= 4 else None, "cei": pctl(pp, 0.8) if n >= 4 else None,
            "cv": statistics.pstdev(pp) / m if n >= 4 and m > 1 else None,
        }

    def team_rates(self, side, t, weeks):
        S = self.O if side == "o" else self.D
        n = len(weeks) or 1
        s = self.add(S[t][w] for w in weeks)
        pw = [w for w in weeks if S[t][w].get("pfp")]
        dbp = sum(S[t][w]["db"] for w in pw)
        return {
            "ppd": div(s["drp"], s["dr"]), "epa": div(s["epa"], s["pl"]), "epap": div(s["dbe"], s["db"]), "epar": div(s["re"], s["car"]),
            "suc": div(s["suc"], s["pl"]), "d3": div(s["d3c"], s["d3"]), "pls": s["pl"] / n, "sec": div(s["sec"], s["secn"]),
            "nh": div(s["nh"], s["pl"]), "pr": div(s["nps"], s["npl"]), "proe": div(s["poe"], s["poen"]), "pa": div(s["pa"], s["fdb"]),
            "mot": div(s["mot"], s["f"]), "ypa": div(s["dby"], s["db"]), "adot": div(s["atair"], s["at"]), "deep": div(s["atd"], s["at"]),
            "yds": div(s["shy"], s["sh"]), "ydd": div(s["dpy"], s["dp"]), "exp": div(s["exp"], s["db"]), "ypc": div(s["ry"], s["car"]),
            "ybc": div(s["ybc"], s["pc"]), "stf": div(s["stf"], s["car"]), "exr": div(s["exr"], s["car"]), "rzt": s["rzt"] / n,
            "rztd": div(s["rztd"], s["rzt"]), "rzp": div(s["rzps"], s["rzpl"]), "i5": s["i5"] / n, "ezt": s["ez"] / n, "fga": s["fga"] / n,
            "prs": div(s["prs"], dbp), "sck": div(s["sck"], s["db"]), "blz": div(s["blz"], s["fdb"]), "to": s["to"] / n,
            "twp": div(s["twp"], s["fdb"]), "tsw": div(s["tgWR"], s["tg"]), "tst": div(s["tgTE"], s["tg"]), "tsr": div(s["tgRB"], s["tg"]),
        }

    def adjusted(self, upto=99, last=None):
        """Punti concessi corretti per gli attacchi affrontati: quanto ha concesso diviso
        quanto quegli attacchi fanno di solito contro gli altri, tirato verso 1 (due partite medie)."""
        A = {k: v for k, v in self.allowed.items() if k[1] < upto}
        made = defaultdict(lambda: defaultdict(list))
        for (d, w), e in A.items():
            for s in SPOTS:
                made[e["by"]][s].append((d, w, e[s]))
        lg = {s: statistics.mean([e[s] for e in A.values()]) if A else 1 for s in SPOTS}
        out = {}
        for d in {k[0] for k in A}:
            wks = sorted((k[1] for k in A if k[0] == d), reverse=True)[:last]
            out[d] = {}
            for s in SPOTS:
                got = exp = 0.0
                for w in wks:
                    e = A[(d, w)]
                    oth = [v for dd, ww, v in made[e["by"]][s] if not (dd == d and ww == w)]
                    got += e[s]
                    exp += (sum(oth) + 2 * lg[s]) / (len(oth) + 2)
                out[d][s] = [rd(got / len(wks), 1), rd((got + 2 * lg[s]) / (exp + 2 * lg[s]), 3)]
        return out, {s: rd(v, 1) for s, v in lg.items()}

    # ------------------------------------------------------------ analisi per giocatore
    def espn_points(self, pid):
        return {r[0]: r[1] or 0 for r in self.weekly.get(str(pid), [])}

    def splits(self, g, pid, adj):
        pts = self.espn_points(pid)
        b = defaultdict(list)
        pos = self.pl[g]["pos"]
        for w in self.weeks_of(g):
            G = self.games.get((self.team_of[g].get(w), w))
            if not G or w not in pts:
                continue
            v = pts[w]
            b["casa" if G["home"] else "fuori"].append(v)
            if G["fav"] is not None:
                b["fav" if G["fav"] > 0 else "sfav"].append(v)
            b["coperto" if G["roof"] else "aperto"].append(v)
            r = (adj.get(G["opp"]) or {}).get(pos)
            if r:
                b["facile" if r[1] >= 1.05 else "dura" if r[1] <= 0.95 else "media"].append(v)
        return {k: [len(v), rd(statistics.mean(v), 1)] for k, v in b.items()}

    def without(self):
        """Con e senza: cosa succede ai compagni quando un giocatore importante manca."""
        out = {}
        by_team = defaultdict(set)
        for g in self.pl:
            for w, t in self.team_of[g].items():
                if w in self.weeks_of(g):
                    by_team[t].add(g)
        for t, gs in by_team.items():
            tw = sorted(self.O[t])
            on = {g: [w for w in self.weeks_of(g) if self.team_of[g].get(w) == t] for g in gs}
            for s in gs:
                r = self.rates(s, on[s])
                if len(on[s]) < 3 or (r["opp"] < 6 and self.pl[s]["pos"] != "QB") or (self.pl[s]["pos"] == "QB" and (r["db"] or 0) < 20):
                    continue
                off = [w for w in tw if w not in on[s] and w <= self.last]
                if len(off) < 2:
                    continue
                res = []
                for g in gs - {s}:
                    a = [w for w in on[g] if w in on[s]]
                    b = [w for w in on[g] if w in off]
                    if len(a) < 2 or len(b) < 2:
                        continue
                    ra, rb = self.rates(g, a), self.rates(g, b)
                    if max(ra["ppg"], rb["ppg"]) < 5:
                        continue
                    res.append([self.pl[g]["id"], len(a), rd(ra["ppg"], 1), rd(ra["opp"], 1), len(b), rd(rb["ppg"], 1), rd(rb["opp"], 1)])
                if res:
                    out[str(self.pl[s]["id"])] = {"t": t, "off": off, "p": sorted(res, key=lambda x: x[2] - x[5])}
        return out

    # ------------------------------------------------------------ cosa anticipa i punti
    def predict(self, proj):
        """Per ogni metrica: nelle 5 partite prima della giornata w, quanto va insieme ai punti
        della giornata w (r) e a quello che la proiezione ESPN non sapeva già (r oltre ESPN)."""
        S = defaultdict(lambda: defaultdict(lambda: [[], [], []]))
        nb = defaultdict(int)
        ctx = {w: self.adjusted(w)[0] for w in range(5, self.last + 1)}
        for g, p in self.pl.items():
            pts, wk = self.espn_points(p["id"]), self.weeks_of(g)
            for w in wk:
                P = (proj.get(p["id"]) or {}).get(w)
                past = [x for x in wk if x < w][-5:]
                if w < 5 or P is None or P < 5 or len(past) < 3 or w not in pts:
                    continue
                r = self.rates(g, past)
                G = self.games.get((self.team_of[g].get(w), w)) or {}
                a = (ctx[w].get(G.get("opp")) or {}).get(p["pos"])
                allp = [pts.get(x, 0) for x in wk if x < w]
                r["_proj"] = P
                r["_def"] = a[1] if a else None
                r["_imp"], r["_fav"] = G.get("imp"), G.get("fav")
                r["_home"] = G.get("home")
                r["_form"] = statistics.mean(allp[-3:]) - statistics.mean(allp) if len(allp) >= 5 else None
                r["_last"] = allp[-1]
                nb[p["pos"]] += 1
                for k, v in r.items():
                    if v is not None:
                        s = S[p["pos"]][k]
                        s[0].append(v); s[1].append(pts[w]); s[2].append(pts[w] - P)
        out = {}
        for pos, m in S.items():
            out[pos] = {k: [rd(corr(x, y), 2), rd(corr(x, z), 2), len(x)] for k, (x, y, z) in m.items() if len(x) >= 40}
        return {"by": out, "n": dict(nb)}

    # ------------------------------------------------------------ uscita
    def export(self, proj):
        teams = sorted(t for t in self.O if t)
        seas, l4 = {}, {}
        for t in teams:
            wk = sorted(self.O[t])
            seas[t] = {s: self.team_rates(s, t, wk) for s in "od"}
            l4[t] = {s: self.team_rates(s, t, wk[-4:]) for s in "od"}
        adj, lg = self.adjusted()
        adj4, _ = self.adjusted(last=4)
        keys, pk = [m[0] for m in TM], [m[0] for m in PM]
        pack = lambda r, ks: [rd(r.get(k)) for k in ks]
        players = {}
        for g, p in self.pl.items():
            wk = self.weeks_of(g)
            if not wk:
                continue
            r, r4 = self.rates(g, wk), self.rates(g, wk[-4:])
            if r["opp"] < 1 and p["pos"] != "QB":
                continue
            use = [k if p["pos"][0] in m[3] else None for k, m in zip(pk, PM)]
            players[str(p["id"])] = {
                "n": len(wk), "s": [rd(r.get(k)) if k else None for k in use], "l": [rd(r4.get(k)) if k else None for k in use],
                "w": [[w, rd(self.P[g][w].get("ppr", 0), 1), rd(self.P[g][w]["xfp"], 1) if self.P[g][w].get("ep") else None,
                       int(self.P[g][w]["tg"]), int(self.P[g][w]["car"]), int(self.P[g][w]["rz"]), int(self.P[g][w]["fr"])] for w in wk],
                "x": self.splits(g, p["id"], adj)}
        return {"last": self.last, "src": self.src,
                "pm": [list(m) for m in PM], "tm": [list(m) for m in TM], "players": players,
                "teams": {t: {"o": pack(seas[t]["o"], keys), "d": pack(seas[t]["d"], keys),
                              "o4": pack(l4[t]["o"], keys), "d4": pack(l4[t]["d"], keys)} for t in teams},
                "adj": adj, "adj4": adj4, "adjLg": lg, "spots": list(SPOTS),
                "wo": self.without(), "pred": self.predict(proj)}


def build(season, pool, weekly, ids, proj, rows, ab):
    if not os.path.exists(os.path.join(RAW, "nflverse", f"pbp_{season}.csv.gz")):
        return {}
    L = Lab(season, pool, weekly, ids, rows, ab)
    L.load()
    out = L.export(proj)
    print(f"  laboratorio NFL: {len(out['players'])} giocatori, {len(out['teams'])} squadre, fino alla giornata {out['last']}"
          f" · fonti mancanti: {', '.join(k for k, v in L.src.items() if not v) or 'nessuna'}")
    return out
