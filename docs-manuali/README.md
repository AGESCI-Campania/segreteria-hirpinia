# Manuali

Sorgenti dei manuali in PDF allegati a ogni release
(docs/plan_preparazione_assemblea.md, R11, D30–D35):

| Manuale | Configurazione | Pagine |
| --- | --- | --- |
| **Manuale di voto in app** (dal telefono) | `mkdocs-voto-app.yml` | `voto/` |
| **Manuale di voto al seggio** | `mkdocs-voto-seggio.yml` | `voto/` |
| **Manuale per il banco e i seggi** | `mkdocs-banco.yml` | `voto/` |
| **Manuale di gestione dell'assemblea** | `mkdocs-gestione.yml` | `gestione/` |
| **Manuale di Pattuglie e Consiglio di Zona** | `mkdocs-pattuglie.yml` | `pattuglie/` |

I tre manuali di voto condividono la cartella `voto/`: le pagine comuni (codice di voto,
scheda, controllo del voto, problemi) esistono una volta sola e ogni manuale le sceglie
con il proprio `nav`. Nei testi la piattaforma si chiama «la piattaforma», mai con il nome
del progetto.

## Guida della piattaforma

La guida principale su Read the Docs (`mkdocs.yml`, testi in `docs-utente/`) copre tutta la
piattaforma. Ha due tipi di pagine:

- **profili** (`docs-utente/profili/`), uno per RdZ e Segreteria, membri di Comitato, incaricati
  Fo.Ca., capigruppo, incaricati alle branche, incaricati ai settori: che cosa vede quella
  persona, che cosa deve fare e quando, con i collegamenti alle pagine per funzione;
- **funzioni** (tutte le altre cartelle): ognuna spiega una funzione, una volta sola. Un profilo
  non ne ripete il contenuto.

Assemblee e Pattuglie hanno i loro manuali, collegati dal menu: la guida non li ricopia.

Come si scrive una pagina:

- italiano semplice, «tu», frasi brevi; prima che cosa si ottiene, poi i passi numerati;
- i nomi di menu, pulsanti e campi in **grassetto**, identici a quelli che si leggono nella
  pagina, controllati sul template e sul form, mai a memoria;
- la piattaforma si chiama «la piattaforma» o «Segreteria Hirpinia», mai con il nome del progetto;
  niente nomi di file, di modelli o codici di decisione;
- si dice chi può fare la cosa descritta e che cosa succede dopo, email comprese;
- le azioni che non si annullano hanno un `!!! warning`;
- una o più schermate per pagina, con un testo alternativo che dice che cosa si vede. Le fanno gli
  script `test_schermate_*.py`, con persone, gruppi e IBAN inventati.

Ogni pagina è elencata in `guida-pagine.toml` con i file della piattaforma che descrive.

## Quando si aggiornano

**Solo alle release**, e solo le pagine e le schermate toccate da modifiche che cambiano ciò che
il manuale dice o mostra: una correzione interna non conta. Le pagine descritte dai manuali sono
elencate in `pagine.toml`, quelle della guida in `guida-pagine.toml`: prima di una release
`mise run guida-da-rivedere v2.3.0` (il tag precedente) dice quali pagine della guida guardare e
per quali file, e segnala le pagine che mancano nell'elenco. Per i manuali la CI avvisa (senza
bloccare) quando una di quelle cambia e la cartella del manuale no
(`verifica_aggiornamento.py`). Se nulla cambia, testo e schermate restano quelli della
release precedente.

Dopo ogni generazione controlla l'indice del PDF: un capitolo a pagina 0 vuol dire che il documento
si è interrotto (vedi il commento su `min-height` in `pdf/styles.scss`).

## Schermate

Si rifanno tutte con un comando, su un database di test usa e getta con **dati
inventati** (mai dati reali di soci):

```bash
mise run manuali-schermate
```

Lo script (`test_schermate.py`) crea un'assemblea di esempio, la apre in Chrome senza
interfaccia (Selenium, già fra le dipendenze di sviluppo; serve Chrome installato) e salva
le immagini in `voto/img/` e `gestione/img/`; prova anche nel browser alcune funzioni
(accesso all'urna, voto, autocompletamento). Su macOS, per WeasyPrint, va
anteposto al comando `DYLD_LIBRARY_PATH=/opt/homebrew/lib`; su Linux non serve.

## PDF

```bash
mise run manuali-build   # site-voto-app/, site-voto-seggio/, site-banco/, site-gestione/, site-pattuglie/
```

## Read the Docs

I manuali dell'assemblea sono pubblicati sullo stesso sito della guida della piattaforma, nella
sottocartella `assemblea/` (`.readthedocs.yaml`, passo `post_build`), e la guida li collega
dal menu «Assemblea di Zona». La versione `stable` segue l'ultima release:

| Manuale | Pagina | PDF |
| --- | --- | --- |
| Gestione | `https://segreteria-hirpinia.readthedocs.io/it/stable/assemblea/gestione/` | `…/assemblea/gestione/pdf/manuale-gestione.pdf` |
| Banco e seggi | `…/it/stable/assemblea/banco/` | `…/assemblea/banco/pdf/manuale-banco.pdf` |
| Voto in app | `…/it/stable/assemblea/voto-app/` | `…/assemblea/voto-app/pdf/manuale-voto-app.pdf` |
| Voto al seggio | `…/it/stable/assemblea/voto-seggio/` | `…/assemblea/voto-seggio/pdf/manuale-voto-seggio.pdf` |

Il manuale delle pattuglie sta in `…/it/stable/pattuglie/`, con il PDF in
`…/pattuglie/pdf/manuale-pattuglie.pdf`; le sue schermate, e quelle della pagina «Pattuglie
e Consiglio» della guida, le fa `test_schermate_pattuglie.py`.

Lo stile comune dei PDF (palette verde della Zona, limiti delle immagini) è in
`pdf/styles.scss`, usato anche dalla guida della piattaforma. Alla pubblicazione di una
release il workflow `release-manuale.yml` genera e allega **solo i manuali cambiati**
dalla release precedente (`manuali_cambiati.py`): testi, pagine descritte in
`pagine.toml`, configurazione MkDocs, stile comune dei PDF o logo; per la guida dei
capigruppo `docs-utente/` e `mkdocs.yml`. Una release che non tocca nessun manuale non ha
PDF allegati: la versione sempre aggiornata resta quella di Read the Docs (`stable`).
