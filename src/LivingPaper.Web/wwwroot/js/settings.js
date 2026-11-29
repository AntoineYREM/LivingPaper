// The lists of models of the settings (PAPER-111). Without this script each list is a form with one button per model: this
// script adds a search over it, lets the arrows walk from the search to the models, and closes a list with Escape.
(() => {
  for (const picker of document.querySelectorAll('details.picker')) {
    const search = picker.querySelector('[data-picker-search]');
    const options = [...picker.querySelectorAll('[data-option]')];
    const nothing = picker.querySelector('.picker__nothing');

    picker.addEventListener('toggle', () => {
      if (picker.open) {
        // One list open at a time.
        for (const other of document.querySelectorAll('details.picker[open]')) {
          if (other !== picker) {
            other.open = false;
          }
        }

        search?.focus({ preventScroll: true });
      }
    });

    search?.addEventListener('input', () => {
      const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
      let shown = 0;
      for (const option of options) {
        const text = option.dataset.option.toLowerCase();
        option.hidden = !words.every((word) => text.includes(word));
        shown += option.hidden ? 0 : 1;
      }

      if (nothing) {
        nothing.hidden = shown > 0;
      }
    });

    picker.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        picker.open = false;
        picker.querySelector('summary').focus();
        return;
      }

      // Enter in the search would send the form with the first model: it chooses nothing.
      if (event.key === 'Enter' && event.target === search) {
        event.preventDefault();
        return;
      }

      if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') {
        return;
      }

      const stops = [search, ...options.filter((option) => !option.hidden).map((option) => option.querySelector('button'))];
      const at = stops.indexOf(document.activeElement);
      if (at >= 0) {
        event.preventDefault();
        stops[Math.max(0, Math.min(stops.length - 1, at + (event.key === 'ArrowDown' ? 1 : -1)))]?.focus();
      }
    });
  }
})();
