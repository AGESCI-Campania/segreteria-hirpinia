# I testi delle email

Puoi cambiare oggetto e testo delle email che la piattaforma manda da sola. Possono farlo
amministratori, Segreteria e Responsabili di Zona, non chi opera su delega.

## Scegli l'email

1. Apri **Amministrazione** → **Impostazioni** e premi **Template email**.
2. Cerca il **Flusso** e premi **Modifica**.

![Elenco «Template email» con flusso, oggetto e «Modifica»](img/email-elenco.jpg)

Le email di Pattuglie e Consiglio compaiono solo se il modulo è acceso.

## Scrivi il testo

In cima alla pagina trovi le **Variabili disponibili per questo template**. Scrivile come
sono, per esempio `{{ causale }}`: all'invio diventano il valore vero. Una variabile scritta
male diventa vuota. `{{ subjectPrefix }}` è il prefisso scelto nelle
[Impostazioni](impostazioni.md) e si usa solo nel testo, non nell'oggetto.

![Modifica di un'email con oggetto, corpo HTML e corpo in solo testo](img/email-modifica.jpg)

- **Corpo html**: la versione con la formattazione. Puoi inserire elenchi, collegamenti,
  tabelle e immagini fino a 5 MB. Se lo lasci vuoto parte solo il testo.
- **Corpo testo**: parte sempre insieme all'HTML. **Genera dal contenuto HTML** lo prepara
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
| Nota spese, rilievo | `motivo`, `link` |
| Nota spese, respinta | `causale` |
| Nota spese, promemoria e report | `elenco` o `elenco_html`, `link` |
| Pattuglie, convocazione | `quando`, `luogo`, `ordine_del_giorno` o `ordine_del_giorno_html` |
| Pattuglie, promemoria | `quando`, `luogo` |
| Pattuglie, verbale pubblicato | `accesso_verbale` |
| Pattuglie, mailing list ferma | `lista`, `link` |

Se un testo già salvato ne è privo, alcune azioni si fermano finché non lo correggi: invito,
codice di voto, rilievo e respingimento di una nota spese.

## Controlla prima di salvare

**Anteprima** mostra l'email con dati di esempio, senza salvare.

![Anteprima dell'email, in HTML e in solo testo](img/email-anteprima.jpg)

**Salva** conferma le modifiche.

!!! warning "Attenzione"
    **Invia email di test a me stesso** prima salva il testo, poi lo manda al tuo indirizzo.
    Controlla che il messaggio arrivi davvero: la conferma sulla pagina non lo garantisce.
