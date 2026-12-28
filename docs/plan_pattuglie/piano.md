# Piano — modulo Pattuglie e Consiglio di Zona (D-72)

Stato: **tutte le milestone (P1–P4) realizzate** il 24/12/2026, da provare. Andrea ha
risposto a tutte le domande lo stesso giorno (§ 9).
Requisiti: `docs/ignored/plan_pattuglie/analisi.md` (19/12/2026, non versionata). Regole già decise: D-72 in
`docs/Catello_Progettazione.md`.

Indice: [1. Stato del codice](#1-stato-del-codice-differenze-trovate) ·
[2. Modello dati](#2-modello-dati) · [3. Service layer](#3-service-layer-una-funzione-per-regola) ·
[4. Interfaccia](#4-interfaccia-e-permessi) · [5. Milestone](#5-milestone) ·
[6. Test](#6-test) · [7. Manuali](#7-manuali-e-documentazione) ·
[8. Deviazioni](#8-deviazioni-e-interpretazioni) · [9. Domande](#9-domande-per-andrea)

---

## 1. Stato del codice: differenze trovate

Verificato il 24/12/2026 su `main`, versione 1.20.0. Quanto descritto nel prompt è
confermato, con queste differenze.

| # | Trovato | Effetto sul modulo |
| --- | --- | --- |
| S1 | **Nessun punto del codice applicativo collega un capo al suo account.** `Capo.utente` viene letto (import, incarichi) ma non l'ho trovato scritto né all'attivazione dell'invito né altrove. D-30 prevede che il ruolo CG nasca all'attivazione dell'account: `verifica_e_completa()` non lo fa | Senza collegamento un componente non può vedere «le proprie presenze» e una nomina non può assegnare il ruolo. Serve in M1 |
| S2 | `Ruolo.clean()` ammette ruoli effettivi solo per email sui domini di `DOMINI_RUOLI_EFFETTIVI` (D-04), tranne ADMIN | Il ruolo da nomina è esente dal vincolo (domanda 1) |
| S3 | `MCZ`, `AEZ`, `IABZ` e `ISZ` hanno perimetro su **tutta la Zona** (`RUOLI_PERIMETRO_ZONA`), e `MCZ` valuta le partecipazioni al contributo (`contributi/valutazione.py`) | La nomina automatica apre anche questi accessi, per scelta (domanda 2) |
| S4 | Gli RdZ usano account funzionali di E9001 (D-33), che non sono collegati a una persona | La nomina riguarda la persona, il ruolo va anche all'account personale (domanda 3) |
| S5 | **L'import CSV registra il trasferimento ma non cessa gli incarichi** nel gruppo lasciato, come invece chiede D-32. In `importazione.py` non c'è alcun riferimento a `IncaricoUnita` | Un capo trasferito resterebbe in pattuglia per il vecchio gruppo → domanda 4 |
| S6 | D-33 dice che E9001 **non ha** un PDF di autorizzazione; l'analisi dice che si importa anche quello. Il codice non esclude E9001, ma accetta solo le funzioni di D-08: le altre diventano errori nel report | Non posso verificarlo: le fixture PDF qui non ci sono. Il piano non dipende da quel PDF, il Comitato viene dall'organigramma |
| S7 | `invia_email_template()` non gestisce allegati | Serve solo se il verbale va allegato → domanda 9 |
| S8 | La ricerca soci esistente (M7) è aperta anche ai CG e cerca solo fra i censiti dell'anno corrente | A inizio anno troverebbe quasi nessuno: serve un quinto perimetro, vedi § 4 |
| S9 | `Pattuglia`/`MembroPattuglia` sono usati solo da `derivazioni.py`, dai suoi chiamanti e da Django admin: nessuna pagina li mostra | Si possono sostituire senza toccare l'interfaccia |

**Materiali.** Ci sono tutti e cinque i modelli Word (`docs/ignored/modelli/`, non
versionati). I due del Comitato restano da parte per la fase successiva. Le Linee Guida
(`docs/ignored/linee_guida/`) sono solo un riferimento.

**«Catello» nell'interfaccia** (solo segnalato, non corretto):
- pagine: `core/home.html` (titolo e intestazione), `404.html`, dieci punti circa nei
  template delle assemblee, i due PDF di partecipazione («Generato da Catello»);
- email: firme e testi di `note_spese/email/*.txt` e `assemblee/email/nomina.txt`, oggetti
  predefiniti in `core/invio_email.py`, e i **template già salvati nel database** dalle
  migrazioni di `core`, che si correggono solo con una migrazione dati o a mano;
- messaggi: `accounts/views.py` (attivazione e recupero), l'help text del codice socio e un
  messaggio d'errore delle assemblee, un'intestazione in `accounts/admin.py`.

---

## 2. Modello dati

Nuova app `apps/pattuglie`. Sostituisce `anagrafica.Pattuglia` e `MembroPattuglia`.

### 2.1 Perché sostituire e non estendere

`Pattuglia` ha branca **e anno obbligatori**: non può rappresentare Formatori, settori e
Consiglio, e lega la composizione all'anno, mentre la regola di inizio anno la vuole
continua. Un organo permanente, con componenti datati, rispetta la regola senza passaggi
d'anno: «la pattuglia E/G il 9/12» è una selezione per data.

### 2.2 Tabelle

**`IncaricoZona`** — una casella dell'organigramma, per anno.
`anno_scout`, `nome`, `area`, `livello_foca_minimo` (1–5), `diarchia`, `partecipa_comitato` e `partecipa_consiglio`
(`NO`/`CON_VOTO`/`SENZA_VOTO`), `delega_tematica`, `gruppi_tutoraggio` (M2M a `Gruppo`),
`ruolo_tipo` (vuoto o `RDZ`/`AEZ`/`MCZ`/`IABZ`/`ISZ`; mai `ADMIN`, `SEGRETERIA`, `CG`),
`ruolo_branca`, `ruolo_settore`, `organo` (FK facoltativa: la pattuglia), `ordine`.

**`NominaZona`** — chi occupa un posto, da quando a quando.
`incarico`, `capo` (`PROTECT`), `posto` (`M`/`F`/`UNICO`), `data_inizio`, `data_fine`,
`cessata_il`, `livello_foca_alla_nomina`, `motivo_deroga`, `nominato_da`. Mai cancellata.

**`Organo`** — ciò che si riunisce. `tipo` (`BRANCA`/`INCARICO`/`CONSIGLIO`), `nome`,
`branca`, `attivo`. Comitato e Comitato Allargato (§ 10) sono altri due tipi, senza nuove tabelle. Il nome
«organo» resta interno al codice.

**`ComponenteOrgano`** — la composizione con storico. `organo`, `capo` (`PROTECT`), `dal`,
`al`, `origine` (`AUTORIZZAZIONE`/`INCARICATO`/`MANUALE`), `gruppo_servizio`, `nomina`,
`qualifica` e `con_voto` (per il Consiglio). Una riga per motivo: chi serve in due gruppi ne
ha due ed è componente finché almeno una è aperta. Vincolo di unicità sulle righe aperte.

**`SpostamentoManuale`** — `capo`, `organo`, `gruppo_servizio`, `verso` (`ENTRA`/`ESCE`),
`registrato_da`, `registrato_il`, `sostituito_il`. Serve una tabella a parte: un'uscita
scritta solo sulla composizione verrebbe annullata dal ricalcolo successivo.

**`SegretarioOrgano`** — `organo`, `capo`, `nominato_da`, `dal`, `al`.

**`Appuntamento`** — riunioni ed eventi insieme, così calendario, sovrapposizioni, iCal e
Google leggono una tabella sola. `organo`, `tipo` (`RIUNIONE`/`EVENTO`), `titolo`, `inizio`,
`fine` (obbligatoria: senza, la contemporaneità non è calcolabile), `giornata_intera`,
`luogo`, `link`, `descrizione`, `stato` (`CONVOCATA`/`SVOLTA`/`ANNULLATA`),
`promemoria_giorni`, `promemoria_inviato_il`, `google_evento_id`.

**`PuntoOdG`** — `appuntamento`, `ordine`, `titolo`, e per il verbale `testo`, `decisioni`,
`compiti`.
**`PuntoPredefinito`** — `tipo_organo`, `ordine`, `titolo`, `attivo`: i punti statutari del
Consiglio, fra cui scegliere quando si convoca (domanda 10). Si copiano nella riunione, così
una modifica all'elenco non cambia i verbali passati.

**`Presenza`** — `appuntamento`, `capo` (`PROTECT`), `esito` (`P`/`A`), unica per coppia. Le
righe nascono quando la riunione diventa «svolta»: sono anche l'elenco congelato dei
convocati, che un import successivo non può più cambiare.

**`Verbale`** — `appuntamento` (1–1), `ora_apertura`, `ora_chiusura`, `premessa`,
`varie_ed_eventuali`, `stato` (`BOZZA`/`PUBBLICATO`), `pubblicato_da`, `pubblicato_il`.
**`AllegatoVerbale`** — `verbale`, `file`, `nome`, `caricato_da`; servito solo da una view
con i controlli di permesso, mai da un URL pubblico.

**`ModelloDocumento`** — `tipo` (verbale e convocazione del Consiglio, carta intestata), `file`, `caricato_da`,
`caricato_il`. Le versioni precedenti restano.
**`TokenCalendario`** — `utente`, `calendario` (§ 10), `token_hash`, `creato_il`, `revocato_il`. Il link si mostra
una volta sola, come i codici monouso.

Tutti registrati in auditlog; `token_hash` escluso.

### 2.3 Migrazione dei dati

1. Crea le tre pattuglie di branca e il Consiglio.
2. Calcola la composizione da `IncaricoUnita`, **non** da `MembroPattuglia`, che contiene
   l'errore della prima branca. Le date di ingresso passate non sono ricostruibili →
   domanda 8.
3. Con una migrazione successiva elimina i due modelli da `anagrafica`, il loro admin e
   `ricalcola_pattuglia()`. `CensimentoCapo.branca` non cambia.

L'organigramma parte vuoto e si compila dall'interfaccia: i nomi reali non vanno in una
migrazione, il repository è pubblico.

---

## 3. Service layer: una funzione per regola

| Modulo | Funzione | Regola |
| --- | --- | --- |
| `anagrafica/foca.py` | `etichetta_livello()` | Formato «3 - CFM»; un valore fuori scala si mostra com'è |
| `anagrafica/censimenti.py` | `ultimo_censimento(capo, anno)` | Censimento dell'anno o, se manca, l'ultimo precedente |
| `anagrafica/sesso.py` | `sesso_da_capo()` | Spostata da `assemblee/elenco.py`, che la richiama |
| `accounts/collegamento.py` | `collega_capo()` | Unico punto che scrive `Capo.utente`, poi allinea CG e ruoli da nomina (S1) |
| `accounts/ruoli_derivati.py` | `sincronizza_ruoli_nomina()` | Apre, aggiorna e chiude i ruoli derivati dalle nomine, con cascata sulle deleghe |
| `pattuglie/organigramma.py` | `salva_incarico()`, `duplica_anno()` | Caselle e avvio del nuovo anno |
| `pattuglie/nomine.py` | `verifica_nomina()`, `nomina()`, `cessa()` | Sesso, soglia Fo.Ca., deroga motivata, posti |
| `pattuglie/composizione.py` | `ricalcola(organo)`, `componenti_al(organo, data)` | Composizione attesa, confronto con le righe aperte, chiusura o apertura |
| | `anno_di_riferimento(gruppo)` | Ultimo anno per cui il gruppo ha importato: è la regola di inizio anno |
| | `spostamenti_da_sostituire()` | Avvisi per l'anteprima dell'import |
| `pattuglie/permessi.py` | `puo_gestire()`, `organi_visibili()`, `presenze_visibili()`, `puo_vedere_verbale()` | Tabella «Chi vede cosa», unico punto |
| `pattuglie/riunioni.py` | `convoca()`, `segna_svolta()`, `annulla()`, `sovrapposizioni()` | Ciclo della riunione e avviso di calendario |
| `pattuglie/presenze.py` | `segna()`, `presenza_effettiva()` | P/A e regola IABZ, sempre derivata |
| `pattuglie/verbali.py` | `salva_bozza()`, `pubblica()` | Ciclo del verbale |
| `pattuglie/documenti.py` | `contesto_verbale()`, `compila_word()`, `converti_pdf()` | Word e PDF |
| `pattuglie/avvisi_email.py` | `invia_convocazione()`, `invia_promemoria()`, `invia_verbale()` | Tre email facoltative |
| `accounts/registrazione_capo.py` | `richiedi()` | Email + codice socio → invito D-20, risposta sempre uguale |
| `pattuglie/calendario.py`, `google_calendar.py` | `ical_per()`, `sincronizza()` | iCal e Google |
| `pattuglie/statistiche.py` | `cruscotto_gruppo()`, `quadro_zona()`, `mie_presenze()` | Unico calcolo per pagine, PDF ed Excel |

**Come si calcola una pattuglia di branca.** Per ogni gruppo attivo: gli incarichi attivi in
unità di quella branca nell'`anno_di_riferimento`, più gli incarichi manuali di anni
successivi, più o meno gli spostamenti manuali non ancora sostituiti. A questi si aggiungono
gli incaricati della branca. Restano fuori i capi disattivati (D-22) e i gruppi non più
attivi (D-24). Vale qualsiasi funzione svolta nell'unità.

**Quando si ricalcola.** Nella stessa transazione di import autorizzazioni, import CSV,
incarichi manuali, stato di un gruppo, nomine. Il ricalcolo è idempotente: se nulla cambia
non chiude né riapre righe, anche se l'import ha ricreato gli `IncaricoUnita`.

**Permessi del modulo.** La gestione di una pattuglia dipende dalla **nomina** e dal capo
collegato all'account, non dal `Ruolo`. Così un incarico senza Ruolo in Zona
può comunque gestire la propria pattuglia.

**Impersonificazione (D-27).** Propongo di precludere nomina, cessazione e pubblicazione del
verbale.

---

## 4. Interfaccia e permessi

- **Menu**: una voce «Pattuglie e Consiglio» in Moduli, con sottovoci Organigramma,
  Pattuglie, Consiglio di Zona, Calendario di Zona, Cruscotto e, per la Segreteria,
  Modelli dei documenti. La voce porta a una panoramica.
- **Quinto perimetro di ricerca soci**, dichiarato: solo Segreteria, RdZ e ADMIN diretti;
  tutti i capi attivi con l'ultimo censimento disponibile, Comitato compreso; match parziale
  su nome, cognome, gruppo e codice socio; restituisce nome, cognome, gruppo, mai recapiti.
  I segretari si scelgono invece dall'elenco dei componenti, senza ricerca.
- **Account di gruppo**: un capogruppo può accedere con l'account funzionale, che non è una
  persona. Le presenze al Consiglio «proprie e dell'altro capogruppo» si ricavano quindi dai
  capigruppo in carica del gruppo, non dall'utente collegato.
- **Comitato**, per la visibilità: chi ha ruolo RdZ, AEZ, MCZ o CGZ, oppure una nomina in un
  incarico di area Comitato. Gli incarichi tecnici «su invito» non vedono le presenze altrui.
- Nessun CSS nuovo. I grafici usano le utility e le variabili del tema.

---

## 5. Milestone

Una alla volta, ciascuna utilizzabile da sola e chiusa dalla checklist di `CLAUDE.md`.

| # | Contenuto | Dipende da |
| --- | --- | --- |
| **P1 Organigramma** | Etichette Fo.Ca., collegamento capo–account, incarichi, nomine, ruoli automatici, duplicazione dell'anno, ricerca | domande 1, 2, 3, 5, 6, 7 |
| **P2a Pattuglie di branca** | Composizione con storico, migrazione, inizio anno, spostamenti manuali, avvisi nell'anteprima | P1, domande 4, 8 |
| **P2b Pattuglie di incarico e Consiglio** | Componenti scelti a mano, composizione del Consiglio, segretari | P2a |
| **P3a Riunioni e presenze** | Riunioni, eventi, ordine del giorno (con i punti statutari del Consiglio), P/A, regola IABZ, Calendario di Zona | P2b, domanda 10 |
| **P3b Verbali** | Bozza e pubblicazione, allegati, Word e PDF, modelli dall'interfaccia | P3a, domande 9, 11, 12, 20 |
| **P3c Email e registrazione** | Tre template, promemoria, registrazione con codice socio | P3b, domande 9, 13, 14 |
| **P3d iCal e Google Calendar** | Token personale, sincronizzazione | P3a, domanda 15 |
| **P4 Cruscotti e statistiche** | Capogruppo, Comitato e Segreteria, componente, grafici, PDF, Excel | P3a, domanda 16 |

Il Comitato come organo, con le sue riunioni, è stato aggiunto in P2b e P3 (domanda 18).

---

## 6. Test

- **Nomine**: stesso sesso bloccato; sesso non noto con avviso; posto vacante; sotto soglia
  senza motivo; area Comitato sotto il livello 5; livello ignoto; stessa persona in due
  incarichi; ruolo aperto, prorogato, scaduto, chiuso con le deleghe; ruolo esplicito già
  presente e non toccato; account collegato dopo la nomina; delegato che prova a nominare.
- **Composizione**: capo in due branche; servizio in due gruppi; IABZ senza servizio; gruppo
  che non ha ancora importato; import che sostituisce uno spostamento; reimport dello stesso
  file senza nuove righe; PDF di un anno precedente importato dopo; trasferimento;
  disattivazione di capo e gruppo; composizione a una data passata.
- **Presenze**: convocati che non cambiano dopo un import; riunione annullata; regola IABZ
  con orari sovrapposti, solo consecutivi, IABZ assente nella propria pattuglia, riunione
  dell'altra pattuglia annullata.
- **Permessi**: ogni cella della tabella, casi negativi compresi, con più ruoli insieme;
  allegati e documenti scaricati per URL diretto.
- **Registrazione**: stessa risposta e stesso stato HTTP per indirizzo ignoto, codice errato,
  capo disattivato, account già esistente; tempi di risposta confrontabili; codice mai in
  chiaro; indirizzo condiviso da due capi.
- **Documenti**: modello senza segnaposto rifiutato al caricamento; caratteri speciali nei
  testi; testo fisso invariato; espressioni pericolose nel modello rifiutate.
- **Email**: placeholder obbligatori; promemoria mai doppio; capo senza email; nessun invio
  reale (`locmem`).
- **Statistiche**: nessuna convocazione, capo entrato a metà anno, capo censito e in
  servizio contato una volta sola.
- **Migrazioni**: su database vuoto e su uno con pattuglie esistenti.

---

## 7. Manuali e documentazione

- Nuovo manuale `docs-manuali/pattuglie/` (gestori e componenti) e sezione `[pattuglie]` in
  `pagine.toml` su `templates/pattuglie/*.html`, `apps/pattuglie/views.py`, `forms.py`,
  `urls.py`. Schermate con dati inventati, `mkdocs-pattuglie.yml`, build nella release e su
  Read the Docs.
- Pagina sul cruscotto nella guida dei capigruppo (`docs-utente/capogruppo/`).
- Il manuale `gestione` delle assemblee non cambia.
- A ogni milestone: `CHANGELOG.md`, `docs/docker.md` per dipendenze e servizi nuovi, e in
  `CLAUDE.md` le regole del modulo, il quinto perimetro e la nuova superficie pubblica.

---

## 8. Deviazioni e interpretazioni

1. **Pattuglie senza anno** (§ 2.1). L'analisi non lo chiede: è la via più semplice per
   rispettare la regola di inizio anno.
2. **Gestione legata alla nomina, non al ruolo** (§ 3): non ogni incarico ha un ruolo.
3. **Verbale con due testi liberi**, «premessa» e «varie ed eventuali», invece di uno: il
   modello del Consiglio ha una sezione dedicata alle varie.
4. **Una riunione diventa «svolta» solo con tutti i P/A segnati**, con un pulsante «segna
   tutti presenti»: così non esiste un terzo stato «non segnato».
5. **Ora di fine obbligatoria** per le riunioni: senza, la regola IABZ non è calcolabile.
6. **Il link iCal è una seconda superficie senza login**, oltre a `apps/voto`: i calendari
   dei telefoni non sanno autenticarsi. Il token finisce nell'URL, quindi anche nei log del
   server. Per questo il file contiene solo titolo, orario e luogo: niente ordine del giorno,
   nomi o link di collegamento.
7. **Calendario Unico filtrato dai permessi**: secondo la tabella, un componente vede solo
   gli appuntamenti della propria pattuglia, quindi per lui la vista «unica» è parziale.
8. **Le presenze seguono il capo**: se cambia gruppo durante l'anno, il nuovo capogruppo vede
   anche quelle precedenti.
9. **Un incarico può superare l'anno associativo** (il Consigliere Generale scade a dicembre
   2027). `duplica_anno()` riporta la nomina con la stessa scadenza e il ruolo non si
   interrompe.
10. **Realizzando P1**: il campo `pattuglia` (nessuna, dalle autorizzazioni, a mano) sostituisce
    per ora la FK `organo`, che arriva con P2a. I ruoli possibili dipendono dall'area
    (Comitato: RdZ, AEZ, Membro; Branche: IABZ; Settori: ISZ; Supporto tecnico: nessuno). Una
    nomina si può preparare per una data futura, anche nell'anno successivo (richiesta di
    Andrea del 24/12/2026): il ruolo nasce con la sua `data_inizio`, che `ruoli_effettivi()`
    ora rispetta, e fino a quel giorno la vede solo chi gestisce l'organigramma. Un incarico mai ricoperto si può eliminare. Il menu mostra
    «Organigramma»; la voce unica del modulo arriva con P2. Il collegamento capo–account sta in
    `anagrafica/collegamento.py` e non in `accounts`, per la direzione delle dipendenze.
    Confermato da Andrea il 24/12/2026: ADMIN e Segreteria nominano dal proprio account, anche
    al posto degli RdZ; in impersonificazione la nomina resta preclusa.
11. **Manuale scritto alla fine**, con P4: con il solo organigramma avrebbe avuto una pagina.
12. **Realizzando P3 e P4**: le riunioni del Comitato non vanno su Google, perché in
    piattaforma le vede solo chi ne fa parte. La convocazione si invia con un pulsante, non
    alla creazione. Il promemoria non parte se la convocazione è stata inviata quando era già
    dovuto. Le
    statistiche di un anno passato usano i capi che il gruppo ha oggi.

---

## 9. Domande per Andrea

Ognuna ha una proposta: se va bene, basta confermarla.

### Prima di P1 — decise da Andrea il 24/12/2026

**1. Ruolo automatico e dominio email.** Il ruolo nato da una nomina vale con **qualsiasi
email**, anche personale. Il vincolo di dominio resta per i ruoli assegnati a mano.

**2. Accessi che arrivano con il ruolo.** Sono **gli stessi** del ruolo assegnato a mano,
anche fuori dal modulo. La scheda di nomina li elenca prima della conferma.

**3. RdZ.** Il ruolo si apre **anche sull'account personale** di chi è nominato, con
scadenza, oltre a quello degli account funzionali. Vale l'obbligo del secondo fattore.

**5. Assistente Ecclesiastico di Zona.** Per l'incarico con ruolo AEZ il livello Fo.Ca. non
si controlla. È l'unica eccezione all'obbligo del livello 5 nel Comitato.

**6. Livello Fo.Ca. non noto.** Vale come sotto soglia: fuori dal Comitato servono conferma e
motivo, nel Comitato la nomina è bloccata. Se manca il censimento dell'anno si usa l'ultimo
disponibile, indicando di che anno è.

**7. Posti senza diarchia.** Sempre **una persona**.

### Prima di P2 — proposte 4 e 8 confermate da Andrea il 24/12/2026

**4. Trasferimenti (S5).** L'import CSV dovrebbe cessare gli incarichi nel gruppo lasciato,
come dice D-32, e oggi non lo fa.
*Proposta*: correggerlo a parte, prima di P2a. Cambia un import già in uso, quindi con un
commit e test propri.

**8. Data di ingresso alla prima attivazione.** Lo storico non esiste.
*Proposta*: 1/10/2026 per chi risulta dalle autorizzazioni correnti, così si possono
registrare le riunioni già svolte quest'anno. È una data convenzionale. In seguito vale il
giorno dell'import.

*Passaggio d'anno di `Pattuglia`*: risolto dal modello (§ 2.1). L'anno di riferimento si
calcola gruppo per gruppo.

### Prima di P3 — decise da Andrea il 24/12/2026

Proposte 10–15 e 20 confermate (la 12 poi superata, vedi sotto). **9: diversa dalla proposta**, tutti leggono i nomi di
presenti e assenti, in un'unica versione del verbale; il PDF va in allegato a chi non ha un
account, il link a chi ce l'ha.

**9. Nomi dei presenti nel verbale.** La tabella dice che un componente vede solo le proprie
presenze, ma il verbale di pattuglia elenca presenti e assenti e va a tutti i componenti,
anche per email.
*Proposta*: elenco nominativo solo nella copia di chi può vedere tutte le presenze; gli altri
leggono «presenti 6 su 8». Chi non ha un account riceve il PDF in allegato in questa
versione, chi ce l'ha riceve il link.

**10. Ordine del giorno del Consiglio.** Nel modello del verbale i dieci punti statutari più
«varie» sono testo fisso, non fra parentesi quadre. Il modello di convocazione però riporta
gli stessi punti con la nota «scegliere di volta in volta uno o più dei seguenti punti».
*Proposta*: convocando il Consiglio si scelgono i punti dall'elenco statutario e se ne
possono aggiungere di liberi. Il verbale riporta solo quelli della riunione, «da 1 a 10» si
adegua al loro numero e dal titolo cade la parola «MODELLO». Tutto il resto non si tocca.

**11. Generazione del Word.**
*Proposta*: `docxtpl` in modalità protetta (sandbox), con segnaposto leggibili come
`{{ ora_apertura }}`. Preparo io i due modelli; al caricamento di uno nuovo l'app controlla i
segnaposto e mostra un'anteprima. *Provato*: su Python 3.14 il modello del Consiglio si
compila, dopo aver convertito in memoria il tipo del file da modello a documento.

**12. Generazione del PDF.** *Superata il 24/12/2026 da Andrea*: PDF con WeasyPrint, come i
verbali dell'Assemblea, senza LibreOffice. L'immagine Docker passa da 1,48 GB a 988 MB; un
modello Word sostituito non cambia il PDF, e va bene perché i modelli durano anni.
*Proposta*: dal Word compilato, con LibreOffice nell'immagine Docker, così i due formati non
divergono. Il partial HTML resta per gli altri PDF. *Provato qui*: i due modelli insieme si
convertono in meno di 2 secondi. Due difetti da risolvere:
- manca il font Tahoma, sostituito da Noto Sans; proverei il Tahoma libero di Wine;
- nella carta intestata la prima riga dell'intestazione finisce sulla banda colorata; nel
  modello del Consiglio no.

L'immagine Docker cresce: la misura la do in P3b. L'alternativa è il partial HTML, più
leggero, ma un modello sostituito dalla Segreteria cambierebbe solo il Word.

**13. Placeholder obbligatori.**

| Email | Obbligatori proposti | Altri |
| --- | --- | --- |
| Convocazione | `quando`, `luogo`, `ordine_del_giorno` (testo o HTML) | `nome`, `organo`, `titolo`, `link`, `invito_registrazione` |
| Promemoria | `quando`, `luogo` | gli stessi della convocazione |
| Verbale pubblicato | `accesso_verbale` (il link, o la frase sull'allegato) | `nome`, `organo`, `quando`, `invito_registrazione` |

**14. Promemoria.**
*Proposta*: 3 giorni prima, modificabile per ogni riunione. Un comando
`pattuglie_periodico` in un container dedicato, ogni ora, come i servizi della Nota Spese;
`promemoria_inviato_il` evita i doppi. Lo stesso comando chiude i ruoli scaduti e riprova la
sincronizzazione con Google.

**15. Google Calendar.** Chi ha accesso al calendario Google vede tutti gli appuntamenti,
senza i permessi del modulo. Chi lo vedrà?
*Proposta*: solo titolo, orario e luogo, e un extra `calendar` separato. L'account di
servizio e la condivisione del calendario restano a tuo carico.

**20. Convocazione del Consiglio in Word e PDF.** Il modello c'è, ma l'analisi non dice di
generarla: parla solo dell'email.
*Proposta*: sì, in P3b, con lo stesso meccanismo del verbale, scaricabile da chi gestisce il
Consiglio. Il testo fisso dice «presso la sede legale sita a […]»: per una riunione altrove
oppure online propongo di sostituire quella frase con il luogo della riunione.

### Prima di P4 — proposta 16 confermata da Andrea il 24/12/2026

**16. Come si calcola la media.** I numeri inventati del mockup fanno la media delle
percentuali dei singoli capi; le statistiche delle assemblee usano il totale delle presenze
diviso il totale delle convocazioni.
*Proposta*: la seconda, per tutto il modulo: chi è stato convocato una volta sola non pesa
quanto chi lo è stato dieci. Il gruppo L/C del mockup non darebbe più per forza 88%.

### Generali

**17. Nomi reali nel repository.** Deciso da Andrea il 24/12/2026: analisi, mockup e prompt
contengono nomi reali, o il link a chi li contiene, e il repository è pubblico. Stanno in
`docs/ignored/plan_pattuglie/`, mai versionati.

**18. Riunioni del Comitato di Zona.** Attive dalla prima versione (Andrea, 24/12/2026).

**19. «Catello» nelle pagine esistenti** (§ 1).
Corretto ovunque lo legga un utente (Andrea, 24/12/2026).

**21. Interruttore del modulo.** Chiesto da Andrea il 26/12/2026: il modulo si disattiva del
tutto da Impostazioni e parte spento in una nuova installazione. Scelte di realizzazione: da
spento i ruoli da nomina si chiudono, perché nessuno potrebbe più cessare la nomina, e tornano
alla riaccensione; anche la registrazione con codice socio è chiusa; chi ha solo un ruolo da
nomina non può spegnerlo.

---

## 10. Decisioni del 28/12/2026: Comitato, deleghe, Allargato, calendari

Prese da Andrea. Dove dicono altro rispetto alle sezioni precedenti valgono queste.

- **Incarichi sempre presenti**, anche vacanti: Responsabili di Zona, Assistente
  Ecclesiastico, Consigliere Generale, Incaricati L/C, E/G e R/S, e i Membri eletti del
  Comitato, che sono in numero libero e senza obbligo di avere un incarico.
- **Deleghe** in un'area propria, senza regole su chi le riceve. Possono guidare una pattuglia.
- **Consigliere Generale**: più di uno, livello 5 senza deroga, in Comitato senza voto. I suoi
  impegni nazionali restano fuori dalla piattaforma.
- **Comitato Allargato**: Comitato più incaricati di Branche e Settori, invitati senza voto. Per
  chi ha una delega si sceglie creando l'incarico. Riunioni e verbali li vede solo chi ne fa
  parte. Il verbale è quello del Comitato più la frase sugli invitati.
- **Calendari**: un link personale per Zona, Comitato e Allargato, con pulsanti diretti. Nessun
  calendario Google per gli ultimi due.
- **Contributo Fo.Ca.**: il Consigliere Generale vede le richieste e non le valuta.

**Dati.** Su `IncaricoZona`: `piu_persone`, `fisso` (uno per anno e tipo) e
`invitato_allargato`. Posto `VARI` per le nomine negli incarichi con più persone. Area
`DELEGHE`, ruolo `CGZ`, organo `ALLARGATO`, modelli di verbale e convocazione dell'Allargato,
`TokenCalendario.calendario`.

**Migrazioni.** `0011` riconosce come fissi gli incarichi esistenti per ruolo e branca, senza
toccarne nome e nomine: fra più candidati vince chi ha nomine, poi il più vecchio. Gli
incarichi `MCZ` non si convertono e quelli mancanti nascono dal service layer. `0014` crea
l'organo e invita Branche e Settori. `0015` assegna i link esistenti al calendario di Zona.

**Interpretazioni, da confermare.**
- Anche i componenti con delega o supporto tecnico invitati all'Allargato non votano; la frase
  del verbale cita solo Branche e Settori, come l'ha scritta Andrea.
- La convocazione dell'Allargato segue il verbale: quella del Comitato più la stessa frase.
- Segreteria, RdZ e amministratori vedono e gestiscono l'Allargato, come il Comitato.
- Assistente Ecclesiastico e Membri eletti votano in Comitato e in Consiglio; il Consigliere
  Generale solo in Consiglio.
- **Non deciso**: se i Membri eletti debbano davvero valutare le richieste Fo.Ca. Conservano il
  permesso che avevano. Per l'Assistente Ecclesiastico non è cambiato nulla.

---

## 11. Mailing list su Google Workspace (28/12/2026)

Regole in D-74, configurazione e prima prova in `docs/mailing-list/google-workspace.md`.

**Interpretazioni, da confermare.**
- Gli RdZ entrano in tutte le liste che non sono di pattuglia, capigruppo compresa: Google fa
  approvare i messaggi solo a chi è membro. Ne ricevono quindi i messaggi.
- In Comitato, Allargato e Consiglio chi non vota è iscritto come gli altri.
- L'elenco degli iscritti su Google lo vedono solo gestori e proprietario.
- La protezione conta solo gli iscritti messi dalla piattaforma: chi è stato aggiunto a mano su
  Google esce senza conferma. In una lista con un solo iscritto ogni sostituzione va confermata.
- Un Assistente di gruppo aggiunto alla lista del Consiglio lo resta anche se esce dal Consiglio
  e poi rientra.
- L'email di avviso parte anche quando un gruppo sparisce da Google.
- **Placeholder obbligatori** della nuova email: `lista` e `link` (deciso da Andrea il 2026-12-28).

**Dati.** `MailingList`, `IscrittoLista`, `AssistenteInLista`, `EsitoLista`,
`TurnoAggiornamento`; in Impostazioni `mailing_list_dominio` e `mailing_list_proprietario`.
