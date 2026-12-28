# Mailing list su Google Workspace

La piattaforma crea e tiene aggiornati i gruppi Google usati come mailing list di
pattuglie, Comitato, Comitato Allargato, Consiglio e capigruppo (D-74). Chi ne fa parte lo
decide la piattaforma: ciò che si cambia a mano su Google viene rimesso com'era.

Finché questi passaggi non sono fatti, la pagina **Mailing list** si può aprire ma nessuna
lista si accende.

## 1. Google Cloud

1. Nel progetto della Zona attivare **Admin SDK API** e **Groups Settings API**. Servono
   tutte e due.
2. Creare un account di servizio **dedicato** alle mailing list: può gestire tutti i gruppi
   del dominio, quindi non va riusato quello di Drive o Calendar.
3. Scaricarne la chiave JSON. Non va mai messa nel repository né mandata per email.

Non serve la delega a livello di dominio.

## 2. Google Workspace

Da [admin.google.com](https://admin.google.com), con un superamministratore del dominio:

1. **Account → Ruoli amministratore → Groups Admin** (in italiano può chiamarsi
   «Amministratore Gruppi»).
2. **Assegna account di servizio** e incollare l'indirizzo dell'account di servizio.

Il ruolo può impiegare fino a 24 ore per avere effetto: nel frattempo Google rifiuta le
richieste.

Serve anche una **casella della Segreteria su quel dominio** (non un gruppo): sarà
proprietaria di ogni lista.

## 3. Configurazione

In `.env`, solo in produzione:

```
GRUPPI_SERVICE_ACCOUNT_JSON={"type":"service_account", ...}
# oppure il percorso del file montato nel container:
# GRUPPI_SERVICE_ACCOUNT_FILE=/run/secrets/gruppi-service-account.json
CALENDAR_EXTRA=calendar
```

`CALENDAR_EXTRA` installa le librerie di Google, le stesse del calendario, quindi serve un
nuovo `docker compose -f compose.prod.yaml up -d --build`. Le mailing list usano solo la
propria chiave: senza, non ripiegano su quella del calendario.

**Mai la stessa chiave in sviluppo**: agirebbe sui gruppi veri della Zona.

Poi, in **Amministrazione → Impostazioni**, controllare il dominio e scrivere il
**proprietario delle mailing list**.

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

Gli indirizzi email dei capi vengono comunicati a Google come iscritti ai gruppi. Prima di
accendere le liste va controllato che l'informativa (pagina `/privacy/` della piattaforma) e
gli accordi della Zona con Google lo prevedano: oggi il testo dice che i dati non sono
comunicati a terzi estranei all'associazione.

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
| Nel progetto Google Cloud va attivata «…» | Attivare quell'API (§ 1). Può servire qualche minuto. |
| Serve il ruolo «Groups Admin» | § 2, poi aspettare fino a 24 ore. |
| Google non accetta le credenziali | La chiave è sbagliata, revocata o copiata a metà. |
| Google non risponde | Nessuna azione: la piattaforma riprova ogni ora. |
| Il gruppo non c'è più su Google | Spegnere la lista e riaccenderla per crearne uno nuovo. |
| Google non accetta la casella del proprietario | Controllare che esista e sia scritta bene in Impostazioni. |

Nei log compaiono solo il numero della lista e il tipo di errore, mai indirizzi.
