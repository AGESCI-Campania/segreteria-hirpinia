// Limite di lunghezza dei campi di testo, uguale in tutte le pagine.
//
// Con `maxlength` il browser taglia senza dirlo un testo incollato troppo lungo.
// Qui il limite resta, ma il testo si vede intero: si dice di quanto supera e non
// si invia finché non si accorcia. Senza JavaScript resta il `maxlength`; il
// controllo vero è comunque sul server.
(function () {
  "use strict";

  // Sotto i 200 caratteri ci sono nomi, codici e indirizzi: un contatore fisso
  // sarebbe solo rumore, e la nota compare soltanto se si supera il limite.
  var SOGLIA_CONTATORE = 200;
  var ATTESA_ANNUNCIO = 1000;
  var CAMPI = "textarea, input:not([type]), input[type=text], input[type=email], " +
    "input[type=search], input[type=tel], input[type=url]";

  var noti = new WeakMap();
  var numero = 0;

  // Conta come Django: spazi esterni tolti, un carattere per code point (in
  // JavaScript un'emoji ne vale due), a capo inviati come \r\n.
  function lunghezza(campo) {
    var testo = campo.value.trim();
    var caratteri = Array.from(testo).length;
    if (campo.tagName === "TEXTAREA") {
      caratteri += testo.split("\n").length - 1;
    }
    return caratteri;
  }

  function parola(quanti) {
    return quanti === 1 ? "1 carattere" : quanti + " caratteri";
  }

  function crea(tag, classe, genitore) {
    var elemento = document.createElement(tag);
    elemento.className = classe;
    if (genitore) {
      genitore.appendChild(elemento);
    }
    return elemento;
  }

  function creaNota(campo, stato) {
    var nota = crea("div", "form-text");
    nota.setAttribute("data-nota-limite", "");
    var regola = crea("span", "", nota);
    regola.id = "limite-campo-" + ++numero;
    regola.textContent = "Al massimo " + parola(stato.limite) + ".";
    nota.appendChild(document.createTextNode(" "));
    // Il contatore cambia a ogni tasto: chi usa un lettore di schermo sente
    // invece l'annuncio, quando smette di scrivere.
    stato.contatore = crea("span", "", nota);
    stato.contatore.setAttribute("aria-hidden", "true");
    stato.annuncio = crea("span", "visually-hidden", nota);
    stato.annuncio.setAttribute("aria-live", "polite");

    // In una riga flessibile (campo e pulsante affiancati) la nota va sotto.
    var vicino = campo;
    if (/flex/.test(getComputedStyle(campo.parentNode).display)) {
      vicino = campo.parentNode;
    }
    vicino.insertAdjacentElement("afterend", nota);

    var descrizioni = campo.getAttribute("aria-describedby");
    campo.setAttribute("aria-describedby", (descrizioni ? descrizioni + " " : "") + regola.id);
    stato.nota = nota;
  }

  function annuncia(stato, testo) {
    clearTimeout(stato.attesa);
    stato.attesa = setTimeout(function () {
      if (stato.annuncio.textContent !== testo) {
        stato.annuncio.textContent = testo;
      }
    }, ATTESA_ANNUNCIO);
  }

  function aggiorna(campo) {
    var stato = noti.get(campo);
    var scritti = lunghezza(campo);
    var troppi = scritti - stato.limite;
    var supera = troppi > 0;

    if (!stato.nota && supera) {
      creaNota(campo, stato);
    }
    if (stato.nota) {
      stato.contatore.textContent = scritti + " su " + stato.limite +
        (supera ? ": " + parola(troppi) + " di troppo" : "");
      stato.contatore.className = supera ? "fg-danger" : "";
      if (supera) {
        annuncia(stato, "Testo troppo lungo: " + parola(troppi) + " di troppo.");
      } else {
        // Un avviso solo quando manca poco, non a ogni pausa.
        var restano = stato.limite - scritti;
        annuncia(stato, restano <= stato.limite / 10 ? "Restano " + parola(restano) + "." : "");
      }
    }
    if (supera) {
      campo.setAttribute("aria-invalid", "true");
    } else if (stato.supera) {
      campo.removeAttribute("aria-invalid");
    }
    // Un campo nascosto non può mostrare il messaggio del browser e bloccherebbe
    // l'invio senza spiegazioni: per quello risponde il server.
    var visibile = campo.getClientRects().length > 0;
    if (supera && visibile) {
      campo.setCustomValidity(
        "Testo troppo lungo: " + scritti + " caratteri, al massimo " + stato.limite +
        ". Togline " + troppi + "."
      );
    } else if (stato.bloccato) {
      campo.setCustomValidity("");
    }
    stato.supera = supera;
    stato.bloccato = supera && visibile;
  }

  function prepara(campo) {
    if (noti.has(campo)) {
      return;
    }
    var limite = parseInt(campo.getAttribute("maxlength") || campo.dataset.limite, 10);
    if (!(limite > 0)) {
      return;
    }
    // Una riga copiata da un'altra porta con sé la nota dell'originale.
    var seguente = campo.nextElementSibling;
    if (seguente && seguente.hasAttribute("data-nota-limite")) {
      var vecchia = seguente.firstElementChild.id;
      var altre = (campo.getAttribute("aria-describedby") || "").split(/\s+/).filter(function (id) {
        return id && id !== vecchia;
      });
      campo.setAttribute("aria-describedby", altre.join(" "));
      seguente.remove();
    }
    campo.dataset.limite = limite;
    campo.removeAttribute("maxlength");
    var stato = { limite: limite, supera: false, bloccato: false };
    noti.set(campo, stato);
    if (limite >= SOGLIA_CONTATORE && campo.type !== "email" && campo.type !== "search") {
      creaNota(campo, stato);
    }
    aggiorna(campo);
  }

  function perOgniCampo(radice, azione) {
    if (radice.matches && radice.matches(CAMPI)) {
      azione(radice);
    }
    radice.querySelectorAll(CAMPI).forEach(azione);
  }

  function aggiornaNoto(campo) {
    if (noti.has(campo)) {
      aggiorna(campo);
    }
  }

  // Anche i campi fuori dal form, collegati con l'attributo `form`.
  function aggiornaForm(form) {
    Array.from(form.elements).forEach(aggiornaNoto);
  }

  perOgniCampo(document, prepara);

  new MutationObserver(function (modifiche) {
    modifiche.forEach(function (modifica) {
      modifica.addedNodes.forEach(function (nodo) {
        if (nodo.nodeType === 1) {
          perOgniCampo(nodo, prepara);
        }
      });
    });
  }).observe(document.body, { childList: true, subtree: true });

  document.addEventListener("input", function (evento) {
    aggiornaNoto(evento.target);
  });
  document.addEventListener("reset", function (evento) {
    // I valori iniziali tornano dopo l'evento.
    setTimeout(aggiornaForm, 0, evento.target);
  });
  // Tornando indietro il browser rimette i testi senza un evento `input`.
  window.addEventListener("pageshow", function () {
    perOgniCampo(document, aggiornaNoto);
  });

  // Un campo compilato da uno script non avvisa: si ricontrolla prima che il
  // browser verifichi il form. Invio da tastiera compreso, che vale come un clic.
  document.addEventListener("click", function (evento) {
    var pulsante = evento.target.closest && evento.target.closest("button, input[type=submit]");
    if (pulsante && pulsante.type === "submit" && pulsante.form) {
      aggiornaForm(pulsante.form);
    }
  }, true);
  // Un form con `novalidate` non viene verificato dal browser.
  document.addEventListener("submit", function (evento) {
    var form = evento.target;
    if (evento.submitter && evento.submitter.formNoValidate) {
      return;
    }
    aggiornaForm(form);
    var troppoLungo = Array.from(form.elements).find(function (campo) {
      return noti.has(campo) && noti.get(campo).bloccato;
    });
    if (troppoLungo) {
      evento.preventDefault();
      evento.stopImmediatePropagation();
      troppoLungo.reportValidity();
    }
  }, true);
})();
