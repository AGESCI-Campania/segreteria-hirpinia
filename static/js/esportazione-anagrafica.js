(function () {
  "use strict";

  // Lo stesso modulo cerca (GET) ed esporta (POST): il token va inviato solo con
  // un'esportazione, altrimenti finirebbe nell'indirizzo della ricerca.
  document.addEventListener("DOMContentLoaded", function () {
    var modulo = document.getElementById("form-esportazione-anagrafica");
    if (!modulo) {
      return;
    }
    modulo.addEventListener("submit", function (event) {
      var esporta = Boolean(event.submitter && event.submitter.hasAttribute("data-esporta"));
      modulo.querySelector('[name="csrfmiddlewaretoken"]').disabled = !esporta;
    });
  });
})();
