// Refreshes the progress of a book while its analysis runs, and reloads the page when it stops moving (done, failed or
// interrupted), so the characters, or the error, appear without any action. Only what changed is updated, so the movement
// of the step at work goes on without starting again (PAPER-104). The page works without this script: a reload shows the
// same thing.
(() => {
  const box = document.getElementById('book-progress');
  if (!box || !box.dataset.refreshUrl) {
    return;
  }

  const everyMs = 3000;
  let timer;

  // Makes an element of the page like the one just received, keeping every node that can be kept.
  const update = (shown, received) => {
    if (shown.nodeName !== received.nodeName) {
      shown.replaceWith(received);
      return;
    }

    if (shown.nodeType !== Node.ELEMENT_NODE) {
      if (shown.nodeValue !== received.nodeValue) {
        shown.nodeValue = received.nodeValue;
      }

      return;
    }

    for (const { name } of [...shown.attributes]) {
      if (!received.hasAttribute(name)) {
        shown.removeAttribute(name);
      }
    }

    for (const { name, value } of [...received.attributes]) {
      if (shown.getAttribute(name) !== value) {
        shown.setAttribute(name, value);
      }
    }

    updateChildren(shown, received);
  };

  // The spaces between two tags are not the same from the page to its part served alone: they are not compared.
  const parts = (node) => [...node.childNodes].filter((child) => child.nodeType === Node.ELEMENT_NODE || child.nodeValue.trim() !== '');

  const updateChildren = (shown, received) => {
    const before = parts(shown);
    const after = parts(received);
    after.forEach((node, index) => {
      if (index < before.length) {
        update(before[index], node);
      } else {
        shown.append(node);
      }
    });
    for (const extra of before.slice(after.length)) {
      extra.remove();
    }
  };

  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(refresh, everyMs);
  };

  async function refresh() {
    if (!document.hidden) {
      let followed = false;
      try {
        const response = await fetch(box.dataset.refreshUrl, { cache: 'no-store', headers: { 'X-Requested-With': 'fetch' } });
        if (response.ok) {
          const received = document.createElement('template');
          received.innerHTML = await response.text();
          updateChildren(box, received.content);
          followed = true;
          if (box.querySelector('[data-state]')?.dataset.state !== 'active') {
            location.reload();
            return;
          }
        }
      } catch {
        // The server is not reachable for the moment: try again at the next turn.
      }

      // A page that can no longer follow must not look at work: its movement stops until it follows again.
      box.classList.toggle('is-stale', !followed);
    }

    schedule();
  }

  document.addEventListener('visibilitychange', schedule);
  schedule();
})();
