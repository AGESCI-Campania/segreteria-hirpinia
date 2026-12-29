(function () {
  "use strict";

  // Allowlist: «Seleziona tutti» vale per le righe visibili (quelle del filtro), e la conferma
  // dice a quanti indirizzi parte l'invito, comprese le righe nascoste dal filtro. Chi è
  // davvero invitabile lo ricontrolla la vista.
  document.addEventListener("DOMContentLoaded", function () {
    var tutti = document.getElementById("seleziona-tutti");
    var invia = document.getElementById("invia-inviti");
    var conteggio = document.getElementById("conteggio-inviti");
    var caselle = Array.prototype.slice.call(document.querySelectorAll(".voce-candidata"));
    if (!tutti || !invia || !conteggio) {
      return;
    }

    function aggiorna() {
      var quanti = caselle.filter(function (casella) {
        return casella.checked;
      }).length;
      var indirizzi = quanti === 1 ? "1 indirizzo" : quanti + " indirizzi";
      tutti.checked = quanti === caselle.length;
      tutti.indeterminate = quanti > 0 && quanti < caselle.length;
      conteggio.textContent = "Selezionati: " + indirizzi + ".";
      invia.disabled = quanti === 0;
      invia.dataset.confermaTitolo = "Inviare l'invito a " + indirizzi + "?";
    }

    tutti.addEventListener("change", function () {
      caselle.forEach(function (casella) {
        if (casella.closest("tr").style.display !== "none") {
          casella.checked = tutti.checked;
        }
      });
      aggiorna();
    });
    caselle.forEach(function (casella) {
      casella.addEventListener("change", aggiorna);
    });
    aggiorna();
  });
})();
