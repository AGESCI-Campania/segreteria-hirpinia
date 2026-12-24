(function () {
  "use strict";

  // «Segna tutti presenti»: riempie solo il modulo, si salva con il pulsante.
  document.addEventListener("click", function (event) {
    var bottone = event.target.closest("[data-tutti-presenti]");
    if (!bottone) {
      return;
    }
    bottone.form.querySelectorAll('input[type="radio"][value="P"]').forEach(function (radio) {
      radio.checked = true;
    });
  });
})();
