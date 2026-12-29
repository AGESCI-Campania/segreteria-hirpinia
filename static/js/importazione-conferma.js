(function () {
  "use strict";

  // Conferma di un'importazione: spegne il pulsante e avvisa di aspettare. È un aiuto: contro
  // la doppia importazione protegge la vista.
  document.addEventListener("DOMContentLoaded", function () {
    var modulo = document.getElementById("form-conferma");
    var avviso = document.getElementById("conferma-in-corso");
    if (!modulo || !avviso) {
      return;
    }
    modulo.addEventListener("submit", function () {
      modulo.querySelector("button").disabled = true;
      avviso.hidden = false;
    });
  });
})();
