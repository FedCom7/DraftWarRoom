# Draft War Room

Console fantasy della lega ESPN **Topina** (`leagueId 1948241900`): formazione, waiver,
partite NFL, draft e archivio. Progetto **isolato**: non legge nulla da
altri progetti a runtime, e tutte le elaborazioni sono negli script qui dentro.

## Avvio rapido

```bash
python3 scripts/serve.py          # http://localhost:8787
```

La pagina si aggiorna **da sola ogni 30 secondi** con punteggi, stato delle partite e
curve dei punti presi da ESPN. In basso a destra c'è la barra di controllo: `↻` forza
l'aggiornamento, `rigenera tutto` rilancia l'intera pipeline in background.

La prima volta (o dopo giorni di stop) servono i dati completi:

```bash
python3 scripts/fetch_sources.py        # scarica tutte le sorgenti in data/raw/
python3 scripts/build_console.py        # calcola tutto in data/build/console.json
python3 scripts/export_console_assets.py
python3 scripts/fetch_images.py                 # foto dei giocatori e loghi NFL (una volta)
python3 scripts/make_icons.py                   # icone del sito in web/icons/ (solo se cambi il disegno)
python3 scripts/build_page.py --mode web        # web/index.html (sito locale)
python3 scripts/build_page.py --mode artifact   # dist/console.html (file unico)
```

## Come è fatto

| Cartella | Cosa c'è |
|---|---|
| `scripts/` | Le quattro fasi: scarico, calcolo, esportazione, assemblaggio della pagina. Più `serve.py`, il server locale. |
| `web/parts/` | I pezzi della pagina (stili, viste, moduli JS). La pagina si assembla da qui. |
| `web/` | Il sito locale: `index.html`, `live.js`, i dati in `web/data/*.js` e le immagini in `web/img/`. |
| `dist/` | La copia a file unico, con i dati dentro, da pubblicare come artifact. |
| `data/raw/` | Le risposte grezze delle sorgenti. |
| `data/build/` | `console.json` (tutto il calcolato) e `console-assets/` (i pezzi per la pagina). |
| `data/vendor/` | **Copia una tantum** dello storico 2019-2025. Vedi il README lì dentro. |
| `data/history/` | **Archivio delle stagioni** (`season_{anno}.json`: analisi e giocatori da ricordare) e le tue stelle e note (`notes_{anno}.json`). Non si cancella: la draft room dell'anno dopo lo legge. |

Due versioni della stessa pagina: quella **web** carica i dati da file esterni e si
aggiorna dal server; quella **artifact** li ha incorporati ed è una fotografia. Il codice
dell'interfaccia è lo stesso, cambia solo come arrivano i dati.

## Le sorgenti, in ordine di priorità

1. **ESPN** — lega, roster, formazioni, punti e proiezioni per giornata, ADP, stato delle
   partite, quote e meteo, **play-by-play in tempo reale**.
2. **Sleeper** — statistiche per giornata (red zone, snap, drop…), età, esperienza, depth chart, giocatori più presi nelle ultime 24 ore.
3. **nflverse** — utilizzo e quote di reparto, snap (attacco e special team), Next Gen
   Stats, punti concessi dalle difese, statistiche di kicker e difese, bollettini medici,
   risultati NFL, play-by-play storico.
4. **Fantasy Football Calculator** — ADP di mercato con deviazione standard, anche storico.
5. **DynastyProcess** — tabella di corrispondenza fra gli id delle varie fonti.

Quando un dato esiste su più fonti vince quella più in alto; quando manca si scende.

### Laboratorio waiver (`scripts/waiver_lab.py`)

Backtest sulle stagioni NFL 2019-2025 (`nflverse/stats_player_week_*` e `snap_counts_*`, scaricati
una volta da `fetch_sources.py`): per ogni giocatore non ancora da titolare e ogni giornata di
taglio misura quali segnali (livello e salto di utilizzo, snap, target share, punti contro punti
attesi dall'utilizzo, compagni assenti, forza dell'attacco) precedono il diventare titolare.
Una regressione logistica per ruolo, validata sugli ultimi due anni, dà la probabilità di
breakout dei giocatori di oggi. `study` misura ogni regola per ruolo: quota di chi diventa titolare,
incertezza (ricampionando i giocatori, non le singole giornate), tenuta anno per anno, coppie di regole
scelte su alcuni anni e riprovate su altri. Una regola vale solo se batte la media con sicurezza e in
almeno 5 anni su 7; le altre si vedono in Analysis ma non contano in Waivers. Esce in `console.json` come `wlab`; il modello è in cache in
`data/build/wlab_model.json`. La pagina Waiver lo usa per protezioni (K/DST migliori e
infortunati da aspettare), panchina da svuotare con scadenza, radar dei liberi e storia dei
non draftati diventati fondamentali.

### Statistiche unite (`scripts/merge_stats.py`)

Per la stagione in corso ogni statistica, giornata per giornata, prende **ESPN se la
fornisce, poi Sleeper, poi nflverse**, e porta con sé la lettera della fonte (E, S, N).
La scheda del giocatore le mostra tutte in "Tutte le statistiche della stagione".

- **ESPN**: punti nello scoring della lega, passaggi, corse, ricezioni, target, YAC,
  primi down, fumble, calci, ritorni, statistiche delle difese.
- **Sleeper** (`api.sleeper.com/stats`, una richiesta per giornata): red zone, drop,
  placcaggi evitati, yard dopo il contatto, snap, air yards, giocate più lunghe,
  ricezioni per distanza, yard nel primo tempo, posizione settimanale nel ruolo.
- **nflverse**: quota target e air yards, WOPR, RACR, EPA, CPOE, PACR, DAKOTA,
  Next Gen Stats; e qualunque campo che manchi alle prime due.

ESPN e Sleeper omettono le statistiche a zero: se una fonte ha il tabellino di quella
giornata, un conteggio assente vale 0 per lei.

I codici numerici delle statistiche ESPN non sono documentati. La loro corrispondenza è
stata **ricavata confrontando i valori sulle stesse partite** (settimane 1-4 del 2026)
con nflverse e con Sleeper: sono usati solo i codici che coincidono almeno nel 99% dei
casi. Quelli che coincidono solo con "partita giocata" sono soglie di punteggio (bonus
40+ yard, "ogni 5 completi"…) e sono esclusi. Se ESPN cambiasse i codici, il confronto
va rifatto.

Escluse di proposito: i campi bonus di Sleeper (regole di punteggio, non statistiche),
le statistiche IDP (la lega non le usa) e i punteggi in formati diversi dal PPR.

## Navigazione: otto pagine

Una riga sola, senza sottopagine. Ogni pagina risponde a una domanda e scorre; il dettaglio di un
giocatore si apre in una finestra.

- **Live** (pagina iniziale): le due sfide, le quattro formazioni con i punti, la curva dei punti, chi deve
  ancora giocare · calendario Topina con bye, scontri diretti e forma.
- **Lineup**: la tua sfida · curva, waiver che contano, posto per posto · percorso verso il titolo ·
  formazione (anche liberi e avversari) · dubbi a confronto · partite e difese · avversario.
- **Waivers**: priorità · mosse migliori, liberi contro titolari, ultime mosse dei rivali · il reparto e il
  testa a testa · chi tenere d'occhio (le regole di Analysis applicate ai liberi) · cosa cercano i rivali · tutti i liberi.
- **Players**: dossier di ogni giocatore, da sfogliare con filtri per ruolo e per liberi, miei e avversari.
  Nelle altre pagine basta cliccare un nome: la finestra del giocatore contiene già lo stesso dossier.
- **NFL**: partite dal vivo · squadre, calendario, chi sale, bollettino.
- **Draft**: pulsante Sala live · piano · tier e valore (con ✓/✗) ·
  simulatore · avversari.
- **Analysis**: chi diventa titolare (studio 2019-2025 sui waiver) · come si vince il draft. Qui si studia;
  le regole che reggono si applicano da sole in Waivers (`DWR_RULES`) e in cima al Draft (`#dn-rules`).
- **Archive**: fuoriclasse e note · diario delle mosse · errori · draft riletto · classifica e movimenti.

I nomi del menu sono in inglese, il resto in italiano; gli indirizzi non cambiano (`#schiero`, `#waiver`, `#archivio`).
Live, sfida in testa e Partite e difese stanno in `web/parts/pV_views.html` e `pV_js.html`.

In Draft i reparti NFL (situazione squadre) sono una sezione normale, dopo Classifica e tier.
Nessuna pagina usa più il blocco chiuso **Altri numeri**; il router lo crea solo se `more` o `cards` non sono vuoti.

Il router è in `web/parts/p10_js2.html`: `PAGES` elenca le sezioni (`view-{id}`) di ogni pagina e le
schede da spostare in Altri numeri. Gli indirizzi delle sezioni (`#lineup`, `#waiver`…) aprono la
pagina e scorrono fin lì; quelli delle pagine tolte (`OLD`) portano alla sezione che le sostituisce.

**Infortuni nel grafico dei punti** (`scripts/injury_marks.py`): INF, Q, ✓ e OUT vengono dal testo delle giocate
e dall'archivio notizie per giocatore di ESPN fantasy (tutta la stagione, in `data/raw/espn_playernews.json`), con
l'ora tradotta in minuto di gioco. Le stesse regole stanno in `web/live.js` per il
sito senza server: vanno cambiate insieme.

**Perché di ogni libero** (`web/parts/pZ_moves.html`, `window.DWR_WHY`): chi propone un giocatore da
prendere passa da qui, così il motivo c'è sempre ed è lo stesso ovunque.

Regola dei grafici (`web/parts/pY_charts.html`, `window.DWRG`): il titolo è la risposta, sotto c'è
il grafico e il pulsante Grafico | Tabella. Grafici piccoli, affiancati.

Le probabilità di vittoria e titolo e le mosse vengono dal **motore unico** (`web/parts/pO_engine.html`,
`window.DWR_ENG`), che ricalcola solo quando cambiano dati, rose o punteggi live.

La ricerca in alto (`#gs-q`) apre giocatori, squadre NFL e pagine.

## Laboratorio NFL (`scripts/nfl_lab.py`, `web/parts/pX_*.html`)

Tutte le metriche di giocatore e di squadra, calcolate dal play-by-play nflverse con le note
FTN, i dati avanzati PFR e i punti attesi ffopportunity (`data/raw/nflverse/`: `ftn_charting_*`,
`pfr_*`, `ep_weekly_*`; se un file manca restano vuote solo le sue voci). Le definizioni sono
nelle liste `PM` (giocatori) e `TM` (squadre). Esce come `web/data/nfllab.js`.

- **Dossier**: i profili dei giocatori, nella pagina Players.
- **Dubbi a confronto** (Schiero): stima del motore più l'incrocio. La difesa è corretta per gli attacchi
  affrontati e divisa per posto (WR1, WR2, altri WR, corse e ricezioni dei RB).
- **NFL**: attacco di una squadra contro la prossima difesa, e chi tocca il pallone.
- **Con e senza**: i compagni quando un giocatore manca (almeno due partite).
- **Cosa conta**: correlazione di ogni metrica con i punti della partita dopo e con lo scarto
  dalla proiezione ESPN. Quasi nulla aggiunge qualcosa alla proiezione: per questo le metriche
  spiegano e fanno da spareggio, ma non cambiano la stima del motore.

## Draft (`web/parts/pZ_values.html`, `pZ_draft.html`, `p8`, `p9`, `p10`)

- **Valori** (`window.DWR_DV`): dalla sesta giornata in poi si usa la lista per il draft dopo
  (`next_list.py`), perché le proiezioni ESPN in stagione valgono solo per le partite che restano.
  A stagione non iniziata tornano le proiezioni ESPN piene.
- **Sala live** (`#console`): *Prova* contro avversari simulati, o rigiocando il 2026; *Dal vivo*
  legge le scelte vere (`/api/draft?season=AAAA`, o direttamente ESPN se il server non c'è). Ordine e
  secondi a scelta vengono da ESPN. Se ESPN è in ritardo o muto si segna a mano dalla lista; appena
  ESPN risponde vince la sua versione. La pagina ricaricata si ricollega da sola (entro 12 ore).
- **Consigli**: per ogni nome, quanto aggiunge alla formazione adesso più il meglio atteso alla scelta
  dopo, su 260 proseguimenti in cui gli avversari scelgono come hanno scelto finora (`pD_js`).
- **Il mio piano** (`#dplan`): probabilità che ogni giocatore arrivi a ogni tua scelta, per posto.
- **Simulatore** (`#dsim`): strategie e prime scelte a confronto. Nel grafico di destra le previsioni
  sbagliano quanto hanno sbagliato nelle draft vere della lega.

## Oggi, Mercato, Rosa, Lega (`web/parts/pZ_season.html`)

Schiero: probabilità di vittoria e titolo, cosa le sposta, la linea del tempo dei dubbi. Waiver: i
liberi ordinati per punti di titolo guadagnati, con il taglio che costa meno. Usano `DWR_ENG.whatIf`.

## Analisi e album (`scripts/analysis_lab.py`, `web/parts/pZ_analysis.html`, `pZ_archive.html`)

`analysis_lab.py` rilegge le stagioni 2019-2025: strategie di draft, scelte riuscite per giro, cosa
fa vincere, errori, chi si ripete. Esce come `web/data/analysis.js` (`DWR_AN`). Le note dell'album
passano da `/api/notes` e compaiono accanto al nome nella sala.

## Rivali (`#rivali`, `web/parts/pQ_*.html`)

Sezione di Waiver. **Da togliere agli avversari**: per ogni avversario che puoi incontrare
nei playoff (la semifinale, e i due possibili della finale pesati per la probabilità di
trovarli) i migliori liberi di ogni reparto entrano nella sua rosa; il motore rifà la sua
formazione e la tua e misura quanto scende il tuo titolo. Accanto, quanto lo alza prenderlo
tu (dai liberi della sezione Formazione) e il valore complessivo del blocco. Sotto: cosa
manca a ogni squadra (titolari per reparto contro la media, riserve sane), come si muove
sul mercato (waiver o svincolati, ruoli, giorno, saldo) e le mosse degli ultimi 21 giorni.

## Archivio (`web/parts/pQ_*.html`, `scripts/next_list.py`)

- **Draft review** (`#draftrev`): valore per pick e chi ha vinto il draft , le tue scelte giro per giro, le zone del draft che hanno reso (ruolo ×
  fascia di giri), lezioni scritte dai numeri e le abitudini al draft 2019-2025 di ogni
  squadra (anticipo sull'ADP, giro del primo QB/RB/WR/TE, K e D/ST).
- **Lista per il prossimo draft** (in Draft, Tier e valore): classifica preliminare calcolata in
  `scripts/next_list.py` e salvata nell'archivio della stagione (chiave `next`). Punti a
  partita di quest'anno e dell'anno prima (metà peso), tirati verso il rimpiazzo con poche
  partite, un quinto alle ultime sei, curva dell'età per ruolo, presenze attese, valore
  sopra il rimpiazzo di una lega a 4 squadre, gruppi dove c'è un salto. Nel sito locale si
  segna chi prendere o evitare (`/api/notes`, campo `flag`); l'anno dopo la draft room
  mostra posizione in lista e segno accanto al giocatore (es. `✓26 #12`).
- **Diario delle mosse** (`#diary`): ogni tua mossa col senno di poi (punti da titolare del
  preso, punti fatti dopo dal lasciato e da chi, saldo, giudizio), punti lasciati in
  panchina giornata per giornata con le sfide perse evitabili, mercato di tutta la lega.

## Formazione playoff (`#lineup`, `web/parts/pP_*.html`)

La formazione che massimizza la **probabilità di vittoria**, non i punti attesi, per ogni
giornata dalla corrente alla finale, e i liberi che alzano la probabilità di titolo.

- **Giocatore**: media della giornata come in Waiver (proiezione ESPN più la forma recente col peso scelto
  da `matchup_lab.form_weight`, oggi zero; nella giornata in corso la proiezione viva), deviazione standard dai suoi
  tabellini riportata al livello di oggi e ristretta verso il σ/media tipico del ruolo,
  floor e ceiling al 10° e 90° percentile, probabilità di giocare dallo stato del bollettino.
  Chi è in dubbio vale la miscela fra lui e la miglior riserva della panchina che gioca
  abbastanza tardi da poter ancora entrare quando escono gli inattivi (90 minuti prima).
- **Avversario** (`scripts/matchup_lab.py`, in `console.json` come `mlab`): la proiezione ESPN
  conosce già la difesa, la forma no. Per QB/RB/WR/TE la forma si moltiplica per
  1 + b·(difesa − 1) + c·(Vegas − 1): *difesa* = punti PPR concessi al ruolo rispetto alla
  lega (metà stagione, metà ultime 4, da tutti i giocatori nflverse), *Vegas* = punti attesi
  della squadra (totale e spread di `games.csv`, o la quota ESPN della giornata) sulla sua
  media (per un D/ST quelli dell'attacco avversario). b e c si stimano sulle stagioni
  2019-2025 (cache in `data/build/mlab_model.json`), si provano sugli ultimi due anni e poi
  sul 2026 insieme alle proiezioni ESPN pre-partita (`espn_week_N.json`): un ruolo usa la
  correzione solo se l'errore scende; la stessa prova decide se correggere anche la
  proiezione ESPN (finora no: ESPN conta già l'avversario) e se Vegas cambia la σ (finora
  no). K e D/ST: solo Vegas, stimato e provato sul 2026. La pagina mostra difesa, Vegas
  ed effetto in punti per ogni giocatore, e la tabella di validazione in "Come si calcola".
- **Partite iniziate**: punti già fatti certi più la media per il tempo che resta
  (`gameState.el`); chi ha già giocato non si sposta.
- **Correlazioni**: misurate a ogni apertura sui tabellini della stagione, per coppia di
  ruoli, fra compagni della stessa squadra NFL e fra avversari della stessa partita
  (scarti standardizzati, ristretti verso zero con poche coppie).
- **Vittoria**: tutte le formazioni valide fra i migliori di ogni reparto (per media e per
  ceiling), P = Φ(Δmedia / σ della differenza) contro la formazione attesa dell'avversario.
  **Titolo** = semifinale × finale; in finale l'avversario è la miscela delle due squadre
  dell'altra semifinale. Il tabellone viene dalle partite ESPN dei playoff; prima, dal seed
  più probabile di `review.outlook.sim`.
- **Waiver**: i migliori liberi di ogni reparto (per media e per ceiling) si aggiungono
  davvero alla rosa, si ricalcolano le formazioni delle giornate di playoff in cui possono
  giocare e si taglia chi costa meno (con l'alternativa accanto). Il guadagno è in punti
  percentuali di probabilità di titolo.

## La stagione (`#campionato`, `web/parts/pV_*.html`)

Tutta la lega insieme, solo sulle giornate concluse: andamento (punti fatti, subiti,
cumulati, media mobile, posizione in classifica), punteggi giornata per giornata colorati
per posizione, punti fatti e subiti con media, mediana, oscillazione e record tutti contro
tutti, media punti per ruolo, quota dei punti per ruolo, titolari contro panchina
(formazione ideale a posteriori, punti persi, sconfitte evitabili), volume di gioco
(target, ricezioni, corse, yard, TD, red zone) e prestazioni migliori. Filtri: titolari,
panchina o tutti; tutta la stagione o le ultime 5 o 3 giornate. Unisce `lg.byWeek`
(formazioni e punti ESPN) e `weekly` (statistiche unite). L'id è `campionato` e non
`season` perché `season` è il nome del blocco Stagione.

## Lega NFL (`#nflleague`, `web/parts/pU_*.html`)

Classifica per division (da `games.csv`), attacchi e difese a confronto (punti, yard,
EPA per giocata, ritmo, quota di passaggi, palle perse, sack; da `stats_team_reg`),
punti fantasy concessi per reparto con la tendenza delle ultime 4 giornate, chi sale e
chi scende per snap e opportunità (ultime 3 partite contro le precedenti), bollettino
infortuni dei giocatori della lega, bye che restano. I dati li prepara `nfl_league()` in
`scripts/build_console.py` (chiave `nfl` del bundle).

## Regole della lega e classifica

`build_console.py` porta nel bundle `rules` (stagione regolare, settimane dei playoff,
seeding, scadenza scambi, tipo e giorni dei waiver) e `standings` (seed, serie,
casa/trasferta, priorità waiver, mosse, proiezione ESPN di rango) lette da
`espn_league.json`. Le pagine non hanno più settimane o scadenze scritte a mano.

Nota sulle proiezioni: in stagione il campo `proj` di ESPN è la proiezione **sul resto
della stagione NFL** (fino alla 18ª), non sull'intera stagione. A gara si divide per le
partite che restano al giocatore (`window.DWR_PPG`), non per 17.

## Struttura delle pagine (`web/parts/pS_css.html`, `web/parts/pS_ui.html`)

Gli stili comuni stanno in `pS_css.html`, caricato in testa: i grafici misurano la loro
card quando si disegnano, quindi la griglia deve essere già nota. `pS_ui.html` ha solo lo
script del taglio delle tabelle lunghe.

Sotto i 1100px le griglie diventano a una colonna; le tabelle che scorrono in
orizzontale tengono fisso il nome; le tabelle lunghe (`data-clip="N"`) mostrano le prime
N righe e un pulsante "Mostra tutte" invece di un riquadro con scroll interno.

I grafici di stagione usano `web/parts/pR_charts.html` (`window.DWRC`): colori fissi per
squadra fantasy (gli stessi ovunque: Sommo azzurro, Oscurus rosso, lasers verde, Capi
arancio), tooltip con `data-tip="Titolo|riga|riga"`, griglia e assi comuni.

## Partite NFL (`#nfl`, `web/parts/pN_*.html`)

In cima alla pagina NFL, un riquadro per ogni partita della giornata, quelle in corso in testa:
punteggio per quarto, cronometro, chi ha la palla, down e red zone, ultima giocata, chi ha
segnato, i giocatori della lega in campo con i punti ESPN. Sotto, tre letture dei palloni
per squadra:

- *Target*: quota target (target del giocatore sui target della squadra), con le ricezioni
  dentro la barra e una tacca sulla quota media della stagione. È il blocco "Targets and
  catches" del live di Topina, esteso a tutte le partite.
- *Corse*: quota delle corse, yard e yard a portata.
- *Passaggi*: completati, yard, TD, intercetti, yard a tentativo.

I dati arrivano dal browser, anche in locale, da `site.api.espn.com` (`scoreboard` e
`summary`, CORS aperto): ogni 30 secondi se c'è una partita in corso, altrimenti ogni 5
minuti. Una partita finita si legge una volta sola. Se ESPN manda un tabellino senza
statistiche dei giocatori (succede, con categorie "xfl"/"ufl"), non viene tenuto come
definitivo e si riprova al giro dopo. Con le frecce si rivedono le giornate passate.

## Waiver (`#waiver`, `web/parts/pW_js.html`)

Tutti i giocatori liberi della lega (il pool ESPN completo, non solo quelli della draft)
contro la tua rosa, con la rosa viva che arriva dal live.

- **Valore atteso di una giornata**: proiezione ESPN di quella settimana, più la
  forma recente solo se il laboratorio trova che aiuta (`mlab.fw`, oggi 0). Proiezione a zero = fuori o in bye.
  Le partite saltate (riga a zero senza snap) non entrano nelle medie.
- **Mosse**: per ogni libero si prova a togliere ognuno dei tuoi e si ricalcola la
  formazione migliore (prima i posti fissi, poi il flex RB/WR) su 1, 2 o 4 giornate. Il
  guadagno è solo quello dei titolari. A parità si taglia chi ha la proiezione più bassa
  nel resto della stagione; le mosse di un reparto danno per fatte quelle del piano negli
  altri, così un giocatore che vale zero non viene "tagliato" per ogni libero.
- **Piano**: fino a quattro mosse in sequenza, ognuna sulla rosa già cambiata.
- **Confronta su → Partite giocate**: la stessa simulazione (mosse, piano, grafico dei
  reparti, Δ in tabella) rifatta sulle giornate della finestra "Forma" con i punti veri.
  Una partita saltata vale la media di stagione del giocatore, così una sola partita
  nella finestra non diventa la sua media. Accanto a ogni guadagno c'è sempre quello
  dell'altra base: quando i due non sono d'accordo, la lettura del testa a testa lo dice.
- **Grafici**: dove i liberi battono i tuoi titolari (per reparto), classifica del
  reparto su 12 misure, volume contro punti (target share per WR/TE, opportunità per i
  RB, yard per i QB), testa a testa con punti e utilizzo giornata per giornata e le
  barre delle statistiche, tabella completa ordinabile con i tuoi in blu.
- **Target share**: quella di nflverse; se manca, target del giocatore sui target della
  squadra in quella giornata (la squadra si riconosce da settimana + avversario, quindi
  regge anche i cambi di maglia). Sulle giornate 1-10 del 2026 lo scarto medio da
  nflverse è 1,2 punti percentuali.

## Analisi di stagione (`scripts/season_review.py`)

Calcolata sulle sole giornate concluse e sui punti dei titolari. La pagina Analisi squadre è stata tolta
(l'analisi della lega sta in Topina); i dati servono ancora a Classifica, Archivio e draft.

- **Da ricordare**: chi ha fatto la differenza in tutta la lega, con etichette
  (fuoriclasse, esplosivo, costante, colpo dal waiver, furto al draft, delusione, tesoro in
  panchina, scartato e poi esploso, mai preso). Nel sito locale si possono aggiungere
  stelle e appunti (`/api/notes`).

A ogni rigenerazione l'analisi si salva in `data/history/season_{anno}.json`. L'anno dopo
la draft room e il value board mostrano un segnale (es. `★26`) accanto a quei giocatori.

## Note

- Le API sportive di ESPN rifiutano gli user agent da browser: per loro non se ne manda.
- `api.sleeper.com` rifiuta lo user agent di Python e quello da browser: si manda quello di curl.
- `/api/live` tiene una cache di 25 secondi e riscarica solo le partite ancora in corso.
- La lega è pubblica, quindi non servono cookie né credenziali.
- I file di giornata (tabellini, statistiche, movimenti) restano in cache solo se scaricati
  almeno due giornate dopo: il registro è `data/raw/_fetched.json`. Un file preso prima
  delle partite verrebbe altrimenti tenuto a zero per sempre.
- ESPN dà i movimenti di mercato una giornata alla volta: si chiedono tutte.
- Le foto dei giocatori arrivano da ESPN: il sito locale le legge da `web/img/`, la copia a
  file unico le incorpora, perché una pagina pubblicata non può caricare immagini esterne.
