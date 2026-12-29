(function () {
  "use strict";

  // Il tema mette sul telefono due menu: il pulsante in alto apre un drawer a sé, quello
  // tondo in basso la sidebar. La sidebar ha anche le voci dell'account («Esci», «Cambia
  // ruolo»): il pulsante in alto apre quella, l'altro non serve.
  var pulsante = document.querySelector(".ag-header-toggler");
  var tondo = document.querySelector(".ag-sidebar__mobile-toggle");
  if (!pulsante || !tondo || !document.getElementById("agSidebar")) {
    return;
  }
  pulsante.setAttribute("data-bs-target", "#agSidebar");
  pulsante.setAttribute("aria-controls", "agSidebar");
  tondo.remove();
})();
