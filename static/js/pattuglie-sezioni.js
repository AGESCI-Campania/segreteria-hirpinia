(function () {
  "use strict";

  // Sul telefono le sezioni secondarie partono chiuse; sugli schermi larghi si aprono tutte.
  document.addEventListener("DOMContentLoaded", function () {
    if (!window.matchMedia("(min-width: 768px)").matches) {
      return;
    }
    document.querySelectorAll("details[data-aperta-su-schermo-largo]").forEach(function (sezione) {
      sezione.open = true;
    });
  });
})();
