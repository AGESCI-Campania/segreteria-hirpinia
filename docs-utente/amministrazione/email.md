# I testi delle email

Puoi cambiare oggetto e testo delle email che la piattaforma manda da sola. Possono farlo
amministratori, Segreteria e Responsabili di Zona, non chi opera su delega.

## Scegli l'email

1. Apri **Amministrazione** → **Impostazioni** e tocca la sezione **Email**.
2. In **Testi delle email** cerca l'email e premi **Modifica**.

![La sezione Email con, in fondo, l'elenco «Testi delle email»](img/email-elenco.jpg)

Le email di Pattuglie e Consiglio compaiono solo se il modulo è acceso.

## Scrivi il testo

In cima alla pagina trovi le **Variabili disponibili in questa email**. Scrivile come
sono, per esempio `{{ causale }}`: all'invio diventano il valore vero. Una variabile scritta
male diventa vuota. `{{ subjectPrefix }}` è il prefisso scelto nelle
[Impostazioni](impostazioni.md#email) e si usa nel corpo, non nell'oggetto.

![Modifica di un'email con oggetto, corpo HTML e corpo in solo testo](img/email-modifica.jpg)

- **Corpo (HTML)**: la versione con la formattazione. Puoi inserire elenchi, collegamenti,
  tabelle e immagini fino a 5 MB. Se lo lasci vuoto parte solo il testo.
- **Corpo (solo testo)**: parte sempre insieme all'HTML. **Genera dal contenuto HTML** lo prepara
  per te.

Se lasci vuoti entrambi, parte il testo predefinito. La firma si aggiunge da sola.

!!! warning "Attenzione"
    Le immagini caricate nelle email sono visibili a chiunque ne abbia l'indirizzo. Non
    inserire dati personali.

## Variabili obbligatorie

Senza queste variabili la persona non potrebbe fare ciò che l'email le chiede. Devono
esserci nel testo e, se c'è, anche nell'HTML, altrimenti non puoi salvare.

| Email | Obbligatorie |
| --- | --- |
| Invito di attivazione | `codice`, `link_attivazione` |
| Assemblea, codice di voto | `codice` |
| Assemblea, nomina | `link` |
| Contributo Fo.Ca., documenti richiesti | `motivo`, `link` |
| Contributo Fo.Ca., partecipazione respinta | `causale` |
| Nota spese, rilievo | `motivo`, `link` |
| Nota spese, respinta | `causale` |
| Nota spese, promemoria e report | `elenco` o `elenco_html`, `link` |
| Pattuglie, convocazione | `quando`, `luogo`, `ordine_del_giorno` o `ordine_del_giorno_html` |
| Pattuglie, promemoria | `quando`, `luogo` |
| Pattuglie, verbale pubblicato | `accesso_verbale` |
| Pattuglie, mailing list ferma | `lista`, `link` |

Se un testo già salvato ne è privo, alcune azioni si fermano finché non lo correggi: invito,
codice di voto, rilievo e respingimento di una nota spese, richiesta di documenti e
respingimento di una partecipazione al contributo.

## Controlla prima di salvare

**Anteprima** mostra l'email con dati di esempio, senza salvare.

![Anteprima dell'email, in HTML e in solo testo](img/email-anteprima.jpg)

**Salva** conferma le modifiche.

!!! warning "Attenzione"
    **Salva e invia una prova a me** salva il testo e poi lo manda al tuo indirizzo, dopo una
    conferma. Controlla che il messaggio arrivi davvero: la conferma sulla pagina non lo garantisce.
