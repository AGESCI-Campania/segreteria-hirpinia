# Mailing list su Google Workspace

La piattaforma crea e tiene aggiornati i gruppi Google usati come mailing list di
pattuglie, Comitato, Comitato Allargato, Consiglio e capigruppo (D-74). Chi ne fa parte lo
decide la piattaforma: ciò che si cambia a mano su Google viene rimesso com'era.

Finché questi passaggi non sono fatti, la pagina **Mailing list** si può aprire ma nessuna
lista si accende.

## Che cosa serve

- Un progetto Google Cloud della Zona. Va bene quello che c'è già, per esempio per l'invio
  delle email con Gmail.
- Nel progetto, il permesso di attivare le API e di creare account di servizio e chiavi: chi è
  **proprietario** del progetto li ha tutti.
- Un **superamministratore** del dominio Google Workspace, per il § 2.
- Una **casella della Segreteria su quel dominio** (non un gruppo): sarà proprietaria di ogni
  lista.

I nomi dei menu sono quelli della console in inglese: in italiano possono cambiare un po'.

### Perché un account di servizio a parte

Un account di servizio è un utente «tecnico»: non ha una casella né una password, si
identifica con una chiave. Quello delle mailing list può gestire **tutti i gruppi del
dominio**, quindi non si riusa quello di Gmail, Drive o Calendar: chi rubasse quell'unica
chiave avrebbe tutti gli accessi insieme, e per revocarla si fermerebbe anche il resto. Può
stare nello stesso progetto degli altri.

## 1. Google Cloud: account di servizio e chiave

### 1.1 Attivare le API

1. Aprire la [libreria delle API](https://console.cloud.google.com/apis/library) e controllare,
   in alto, che il progetto scelto sia quello della Zona. Se non ce n'è uno, crearlo da lì.
2. Cercare **Admin SDK API**, aprirla e premere **Enable**.
3. Fare lo stesso con **Groups Settings API**. Servono tutte e due.

### 1.2 Creare l'account di servizio

1. Menu **IAM & Admin → Service Accounts** →
   [**Create service account**](https://console.cloud.google.com/iam-admin/serviceaccounts).
2. **Nome**: per esempio `catello-mailing-list`. Google ne ricava l'ID, che poi non si cambia
   più. Nella descrizione conviene scrivere a che cosa serve.
3. Premere **Create and continue** e saltare i passaggi facoltativi, **senza assegnare ruoli**:
   i ruoli di Google Cloud non danno accesso ai gruppi di Workspace, quello arriva dal § 2.
4. Premere **Done**.
5. Nell'elenco copiare l'**indirizzo email** dell'account: finisce con
   `.iam.gserviceaccount.com`. Serve al § 2.

### 1.3 Creare la chiave

1. Aprire l'account appena creato, scheda **Keys**.
2. **Add key → Create new key**, tipo **JSON**, **Create**.
3. Si scarica un file: è **l'unica copia**, Google non lo fa riscaricare.

Chi ha quel file può agire sui gruppi della Zona: non va messo nel repository, mandato per
email o incollato in una chat. Se si perde o finisce in mani sbagliate, dalla stessa scheda si
elimina la chiave e se ne crea un'altra.

Se Google dice che la creazione delle chiavi è bloccata, è una regola dell'organizzazione
(`iam.disableServiceAccountKeyCreation`), attiva da sola nelle organizzazioni create dal
3 maggio 2024. Chi amministra i criteri dell'organizzazione può esentare questo progetto:
[istruzioni di Google](https://cloud.google.com/iam/docs/keys-create-delete).

## 2. Google Workspace: il permesso sui gruppi

Da [admin.google.com](https://admin.google.com), con un superamministratore del dominio:

1. Menu **Account → Admin roles** (Ruoli amministratore).
2. Sulla riga **Groups Admin** (può chiamarsi «Amministratore Gruppi») premere
   **Assign admin**.
3. Premere **Assign service accounts**, incollare l'indirizzo del § 1.2, poi **Add** e
   **Assign role**.

Di solito il ruolo vale quasi subito, ma può impiegare fino a 24 ore: nel frattempo Google
rifiuta le richieste. Se il dominio richiede l'approvazione di più amministratori, un altro
superamministratore deve confermare entro 3 giorni.

Non serve la delega a livello di dominio: l'account agisce con il proprio ruolo, non a nome di
una persona. Il ruolo Super Admin non serve, e Google non lo permette.

## 3. Configurazione in produzione

### 3.1 Inserire la chiave

In `.env` la chiave va su **una sola riga**, senza apici intorno:

```
GRUPPI_SERVICE_ACCOUNT_JSON={"type":"service_account", ...}
# oppure il percorso del file montato nel container:
# GRUPPI_SERVICE_ACCOUNT_FILE=/run/secrets/gruppi-service-account.json
CALENDAR_EXTRA=calendar
```

Il file scaricato è su più righe. Questo comando, dal computer dove si trova, lo mette su una
riga e lo aggiunge a `.env`, senza lasciarne una copia sul server. Vanno cambiati `SERVER`,
`CARTELLA` (quella di `compose.prod.yaml`) e il percorso del file:

```bash
ssh SERVER 'cd CARTELLA && cp -p .env .env.prima-mailing-list && K=$(python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"type\"]==\"service_account\"; print(json.dumps(d,separators=(\",\",\":\")))") && printf "\nGRUPPI_SERVICE_ACCOUNT_JSON=%s\nCALENDAR_EXTRA=calendar\n" "$K" >> .env && echo "chiave inserita"' < ~/Downloads/NOME-DEL-FILE.json
```

Va eseguito **una volta sola** e deve rispondere «chiave inserita». Se in `.env` ci sono già
`GRUPPI_SERVICE_ACCOUNT_JSON` o `CALENDAR_EXTRA`, modificare quelle righe a mano. Quando
tutto funziona, eliminare `.env.prima-mailing-list` (contiene le altre credenziali) e il file
scaricato, o conservare quest'ultimo in un gestore di password.

### 3.2 Riavviare

```bash
docker compose -f compose.prod.yaml up -d --build
```

`CALENDAR_EXTRA` installa le librerie di Google, le stesse del calendario, quindi non basta
riavviare: serve `--build`. Le mailing list usano solo la propria chiave: senza, non ripiegano
su quella del calendario.

**Mai la stessa chiave in sviluppo**: agirebbe sui gruppi veri della Zona.

### 3.3 Impostazioni della piattaforma

In **Amministrazione → Impostazioni**:

1. accendere **Modulo Pattuglie e Consiglio di Zona attivo** e **salvare**: i campi qui
   sotto e la pagina delle mailing list compaiono solo dopo;
2. controllare il dominio delle mailing list;
3. scrivere il **proprietario delle mailing list**, cioè la casella della Segreteria;
4. se servono, scrivere le **caselle della Zona** da iscrivere a tutte le liste, una per riga: nel
   primo elenco quelle che ricevono i messaggi, nel secondo quelle che scrivono soltanto. Possono
   essere di un altro dominio. Aggiungerle a mano su Google non basta: la notte dopo escono.

## 4. Verifica

In **Pattuglie e Consiglio → Mailing list** premere **Controlla il collegamento**. Legge
soltanto. Dice che cosa manca: una delle due API, il ruolo, la chiave.

## 5. Prima prova

Alcuni comportamenti di Google non si sono potuti provare durante lo sviluppo. Conviene
partire da una lista piccola, meglio una pattuglia di incarico di prova, e controllare:

1. **Accensione**: il gruppo nasce con l'indirizzo giusto e gli iscritti attesi.
2. **Impostazioni del gruppo** su [groups.google.com](https://groups.google.com): gli
   iscritti **non possono uscire** da soli, e i messaggi in attesa li **approvano anche i
   gestori**, cioè gli incaricati, non solo il proprietario. Sono le due impostazioni mai
   verificate dal vero (`whoCanLeaveGroup`, `whoCanModerateContent`).
3. **Un messaggio da un iscritto** arriva a tutti; rispondendo si scrive a tutta la lista.
4. **Un messaggio da un indirizzo esterno** resta in attesa e l'incaricato riceve l'avviso.
5. **Il proprietario non riceve copia** dei messaggi ma può approvarli.
6. **Due grafie dello stesso Gmail**: mettere in anagrafica un indirizzo con un punto in più
   o in meno rispetto a quello già iscritto (`nome.cognome@` e `nomecognome@`), attendere
   l'aggiornamento e premere **Aggiorna adesso**. La persona deve restare iscritta.
7. **Aggiungere una persona a mano** su Google e premere **Aggiorna adesso**: deve sparire.

Solo dopo accendere le altre, una alla volta.

## 6. Informativa privacy

Gli indirizzi email dei capi vengono comunicati a Google come iscritti ai gruppi. L'informativa
(pagina `/privacy/` della piattaforma) lo dice, nella sezione «Mailing list». Prima di accendere
le liste controlla che la versione pubblicata la contenga e che gli accordi della Zona con Google
(termini sul trattamento dei dati, nella Console di amministrazione) siano stati accettati.

L'informativa dice anche che il gruppo non conserva un archivio dei messaggi: se lo attivi su
Google, va cambiata.

## Come funziona

- Ogni cambio di nomine, autorizzazioni, componenti o email aggiorna le liste subito dopo il
  salvataggio. Il servizio `pattuglie-periodico` riprende ogni ora ciò che non è riuscito e
  una volta per notte, dopo le 3, confronta tutto con Google, impostazioni comprese.
- Un aggiornamento che toglierebbe tutti gli iscritti, o almeno due e più della metà, si
  ferma e avvisa la Segreteria con una sola email. Lo stesso se da Google mancano altrettanti
  iscritti. Si sblocca dalla pagina della lista, dopo aver visto chi entra e chi esce.
- Un gruppo che sparisce da Google non viene ricreato da solo. La piattaforma non elimina mai
  un gruppo: spegnere una lista ferma solo gli aggiornamenti.
- I gruppi creati a mano non vengono mai toccati: se l'indirizzo è occupato se ne sceglie un
  altro.
- Per riconoscere un gruppo come proprio anche se la connessione cade durante la creazione,
  la piattaforma scrive un codice nella sua descrizione. Non va cancellato prima che la lista
  risulti accesa.

## Se qualcosa non va

| Messaggio | Che cosa fare |
| --- | --- |
| Nel progetto Google Cloud va attivata «…» | Attivare quell'API (§ 1.1). Può servire qualche minuto. |
| Serve il ruolo «Groups Admin» | § 2, poi aspettare fino a 24 ore. |
| Google non accetta le credenziali | La chiave è sbagliata, revocata o copiata a metà: crearne un'altra (§ 1.3) e sostituirla in `.env`. |
| Google non risponde | Nessuna azione: la piattaforma riprova ogni ora. |
| Il gruppo non c'è più su Google | Spegnere la lista e riaccenderla per crearne uno nuovo. |
| Google non accetta la casella del proprietario | Controllare che esista e sia scritta bene in Impostazioni. |

Nei log compaiono solo il numero della lista e il tipo di errore, mai indirizzi.
