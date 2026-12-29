(function () {
  "use strict";

  // Chiede conferma prima di inviare un modulo: basta mettere sul pulsante di invio
  //   data-conferma="Che cosa succede, e se si può tornare indietro."
  // e, se servono, data-conferma-titolo e data-conferma-azione (il testo del pulsante).
  // È un aiuto a chi usa la pagina, non un controllo: i permessi e le regole restano nella vista.
  var finestra = null;
  var inAttesa = null;

  function elemento(tag, classe, testo) {
    var e = document.createElement(tag);
    if (classe) {
      e.className = classe;
    }
    if (testo) {
      e.textContent = testo;
    }
    return e;
  }

  function crea() {
    finestra = elemento("dialog", "dialog");
    finestra.id = "conferma-azione";
    finestra.setAttribute("aria-labelledby", "conferma-azione-titolo");
    finestra.setAttribute("aria-describedby", "conferma-azione-testo");

    var testata = elemento("div", "dialog-header");
    var titolo = elemento("h2", "dialog-title h5");
    titolo.id = "conferma-azione-titolo";
    testata.appendChild(titolo);

    var corpo = elemento("div", "dialog-body");
    var testo = elemento("p", "mb-0");
    testo.id = "conferma-azione-testo";
    corpo.appendChild(testo);

    var piede = elemento("div", "dialog-footer");
    var no = elemento("button", "btn-outline theme-secondary", "Annulla");
    no.type = "button";
    var si = elemento("button", "btn-solid");
    si.type = "button";
    piede.append(no, si);

    finestra.append(testata, corpo, piede);
    document.body.appendChild(finestra);

    no.addEventListener("click", function () {
      finestra.close();
    });
    si.addEventListener("click", function () {
      var pulsante = inAttesa;
      finestra.close();
      if (pulsante) {
        pulsante.dataset.confermato = "si";
        pulsante.form.requestSubmit(pulsante);
        delete pulsante.dataset.confermato;
      }
    });
    finestra.addEventListener("close", function () {
      inAttesa = null;
    });
    finestra.titolo = titolo;
    finestra.testo = testo;
    finestra.si = si;
    finestra.no = no;
  }

  document.addEventListener("submit", function (event) {
    var pulsante = event.submitter;
    if (event.defaultPrevented || !pulsante || !pulsante.dataset.conferma) {
      return;
    }
    if (pulsante.dataset.confermato === "si" || typeof HTMLDialogElement === "undefined") {
      return;
    }
    event.preventDefault();
    if (!finestra) {
      crea();
    }
    finestra.titolo.textContent = pulsante.dataset.confermaTitolo || "Confermi?";
    finestra.testo.textContent = pulsante.dataset.conferma;
    finestra.si.textContent = pulsante.dataset.confermaAzione || pulsante.textContent.trim();
    finestra.si.className =
      "btn-solid " + (pulsante.classList.contains("theme-danger") ? "theme-danger" : "theme-primary");
    finestra.showModal();
    inAttesa = pulsante;
    finestra.no.focus();
  });
})();
