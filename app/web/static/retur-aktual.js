/* Progressive form fields only. The server remains the sole stock writer. */
(function () {
  'use strict';
  document.querySelectorAll('[data-retur-bentuk]').forEach(function (row) {
    if (row.dataset.returBentukSiap) return;
    row.dataset.returBentukSiap = '1';
    var choice = row.querySelector('[data-bentuk-pilihan]');
    var intact = row.querySelector('[data-retur-kemasan]');
    var loose = row.querySelector('[data-retur-curah]');
    var count = intact.querySelector('[name="jumlah"]');
    function update() {
      var partial = choice.value === 'curah';
      intact.hidden = partial;
      loose.hidden = !partial;
      // Keep the ordered legacy `jumlah` form contract while removing
      // inactive browser constraints. The server uses actual kg only when
      // the operator explicitly selects this stock form.
      count.type = partial ? 'hidden' : 'number';
      count.required = !partial;
      loose.querySelectorAll('input').forEach(function (input) {
        input.disabled = !partial;
        input.required = partial;
      });
    }
    choice.addEventListener('change', update);
    update();
  });
}());
