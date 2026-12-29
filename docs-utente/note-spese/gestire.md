# Gestire le note spese

Se sei Responsabile di Zona, della Segreteria o amministratore, vedi tutte le note: le
verifichi, le approvi e le paghi.

## Prendi in carico e verifica

Le note appena inviate sono in **Nota Spese** → **Note spese**, con stato **Inviata**. Aprine
una e premi **Prendi in carico**.

**Verifica note spese** elenca invece quelle già prese in carico e non ancora pagate. La
colonna **Eccezioni** segnala un incarico scritto a mano, un possibile doppione o un budget
superato. Sono avvisi: non bloccano. Con **Solo con eccezioni** vedi solo quelle.

![Elenco «Verifica note spese» con stato ed eccezioni di ogni nota](img/verifica.jpg)

## Decidi

Nella nota **In verifica** trovi quattro pulsanti.

![Nota in verifica con «Approva», «Richiedi integrazione», «Richiedi conferma», «Respingi»](img/in-verifica.jpg)

- **Approva**: la nota passa al pagamento.
- **Richiedi conferma**: scegli la **Riga oggetto del rilievo** e scrivi il **Motivo del
  rilievo**. La persona deve confermare.
- **Richiedi integrazione**: per chiedere un altro giustificativo.
- **Respingi**: scrivi la **Causale del respingimento**, obbligatoria.

![Modulo del rilievo con la riga e il motivo](img/rilievo.jpg)

!!! warning "Non usare «Richiedi integrazione»"
    Al momento la persona non può caricare il file richiesto e la nota resta bloccata.
    Usa **Richiedi conferma**, oppure respingi spiegando che cosa manca.

![Pagina di respingimento con il campo della causale](img/respingi.jpg)

!!! warning "Attenzione"
    Il respingimento non si annulla.

## Autorizzazione dei Responsabili

Se è richiesta, sulla nota **Approvata** un Responsabile di Zona preme **Autorizza (RdZ)**.
Deve accedere con una delle caselle di funzione dei Responsabili. Se ne servono due, la nota
resta **Approvata** finché non ci sono entrambe le firme.

## Liquida

Premi **Liquida** e compila **Anno di liquidazione**, **Modalità di pagamento** (**Contanti**
o **Bonifico**) e **Data di pagamento**. Per il bonifico serve il **Riferimento di
tracciabilità**.

![Modulo di liquidazione con anno, modalità, data e riferimento](img/liquida.jpg)

!!! warning "Attenzione"
    Una nota liquidata non torna indietro. Controlla l'**Anno di liquidazione**: l'anno
    associativo si indica con l'anno in cui finisce (il 2026/27 è **2027**), ma il campo
    propone l'anno del calendario.

## Eventi

In **Eventi** crei un evento con **Nuovo evento**, controlli quelli creati dai capi con
**Valida** e li correggi con **Modifica**. **Fondi con...** sposta tutte le note di un
doppione sull'evento scelto in **Fondi in**.

![Elenco «Eventi» con stato, note collegate e azioni](img/eventi.jpg)

!!! warning "Attenzione"
    La fusione elimina l'evento di partenza e non si annulla.

## Esporta

**Esporta note spese** produce un file delle sole note liquidate. Scegli **Anno di
liquidazione**, **Raggruppamento** (**Centro di costo**, **Evento**, **Capo**, **Riepilogo
per il bilancio**) e **Formato** (**CSV** o **XLSX**), poi premi **Esporta**.

![Modulo di esportazione con anno, raggruppamento e formato](img/esporta.jpg)

## Impostazioni della nota spese

Le cambiano solo Responsabili di Zona e amministratori, da **Amministrazione** →
**Impostazioni Nota spese**.

- **Autorizzazione RdZ**: **Nessuna**, **Singola** o **Doppia** (un Responsabile e una
  Responsabile).
- **Giorni di invio** e **Report orario**: quando mandare ai **Destinatari** scelti il
  riepilogo delle note non liquidate. Senza giorni, non parte.

![Pagina «Impostazioni Nota spese»](img/impostazioni.jpg)

Categorie, centri di costo, budget e tariffe al chilometro si configurano
nell'amministrazione tecnica. Senza una tariffa valida alla data della spesa non si possono
inserire righe auto.

## Per conto di un capo

In **Nuova nota** puoi indicare il **Codice socio del beneficiario**. Chi compila la nota la
può inviare, confermare e annullare. Vedi [Compilare una nota spese](compilare.md).
