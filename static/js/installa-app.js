(function () {
  "use strict";

  // Installazione dell'app. Chrome, Edge e Samsung Internet dicono quando si può (evento
  // beforeinstallprompt) e aprono la loro finestra; iPhone, iPad, Safari sul Mac e Firefox su
  // Android no: lì si mostrano i passaggi. Mai se l'app è già aperta dalla sua icona.
  var CHIAVE = "catello-installa-app-chiuso";
  var GIORNI = 30;
  var evento = null;

  function installata() {
    return navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
  }

  function istruzioni() {
    var chi = navigator.userAgent;
    // iPadOS si presenta come un Mac, ma ha lo schermo che si tocca.
    if (/iPhone|iPad|iPod/.test(chi) || (/Macintosh/.test(chi) && navigator.maxTouchPoints > 1)) {
      return "ios";
    }
    if (/Android/.test(chi) && /Firefox\//.test(chi)) {
      return "android";
    }
    if (/Macintosh/.test(chi) && /Version\/[\d.]+ Safari\//.test(chi)) {
      return "mac";
    }
    return "";
  }

  function chiusoDaPoco() {
    try {
      var quando = Date.parse(localStorage.getItem(CHIAVE) || "");
      return !Number.isNaN(quando) && Date.now() - quando < GIORNI * 86400000;
    } catch (e) {
      return false;
    }
  }

  function aggiorna() {
    var si = !installata() && (evento !== null || istruzioni() !== "");
    document.querySelectorAll("[data-installa-app]").forEach(function (e) {
      e.classList.toggle("d-none", !si);
    });
    var invito = document.getElementById("invito-app");
    if (invito) {
      invito.classList.toggle("d-none", !si || chiusoDaPoco());
    }
  }

  function installa() {
    if (evento) {
      var daUsare = evento;
      evento = null; // si può usare una volta sola
      daUsare.prompt();
      daUsare.userChoice.then(aggiorna);
      return;
    }
    var finestra = document.getElementById("installa-app");
    finestra.querySelectorAll("[data-istruzioni]").forEach(function (e) {
      e.hidden = e.dataset.istruzioni !== istruzioni();
    });
    finestra.showModal();
  }

  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    evento = e;
    aggiorna();
  });
  window.addEventListener("appinstalled", function () {
    evento = null;
    aggiorna();
  });

  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-installa-app]")) {
      installa();
    } else if (e.target.closest("#invito-app-chiudi")) {
      try {
        localStorage.setItem(CHIAVE, new Date().toISOString());
      } catch (errore) {
        // Navigazione privata: ricompare la prossima volta.
      }
      document.getElementById("invito-app").classList.add("d-none");
    }
  });

  // La barra del telefono prende il colore scelto nelle Preferenze.
  var colore = document.querySelector('meta[name="theme-color"]');
  var scelto = getComputedStyle(document.documentElement).getPropertyValue("--ag-primary-solid").trim();
  if (colore && scelto) {
    colore.content = scelto;
  }
  aggiorna();
})();
