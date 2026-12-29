(function () {
  "use strict";

  // Mette la data di partenza comune nelle righe che non hanno un tutor salvato.
  // Senza JavaScript il riquadro resta nascosto e le date si scrivono riga per riga.
  document.addEventListener("DOMContentLoaded", function () {
    var riquadro = document.getElementById("data-comune");
    var data = document.getElementById("data-comune-valore");
    if (!riquadro || !data) {
      return;
    }
    riquadro.hidden = false;
    riquadro.querySelector("button").addEventListener("click", function () {
      if (!data.value) {
        return;
      }
      document.querySelectorAll("input[data-senza-tutor]").forEach(function (campo) {
        campo.value = data.value;
      });
    });
  });
})();
