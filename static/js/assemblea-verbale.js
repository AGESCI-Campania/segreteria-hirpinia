(function () {
  "use strict";

  // Note finali del verbale: solo formattazione del testo, nessuna immagine (né
  // plugin né incolla/trascina). Il server sanifica comunque con
  // apps/assemblee/verbale.py::sanifica_note_finali().
  if (!window.tinymce) {
    return;
  }
  window.tinymce.init({
    selector: "#id_note_finali",
    license_key: "gpl",
    base_url: document.currentScript.dataset.baseTinymce,
    suffix: ".min",
    plugins: "lists",
    toolbar: "undo redo | bold italic underline | bullist numlist",
    menubar: false,
    branding: false,
    height: 260,
    valid_elements: "p,br,strong/b,em/i,u,ul,ol,li",
    paste_data_images: false,
    block_unsupported_drop: true,
  });
})();
