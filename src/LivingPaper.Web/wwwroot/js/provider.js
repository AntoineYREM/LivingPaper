// The models of a provider (PAPER-112). Without this script the search is a form sent with its button, "Show more" is a
// link and "Keep" is a form: this script asks the server for the same pages and puts their results in place, so the search
// answers as one types and the list stays under the finger. The server writes all the markup; if anything fails, the form
// or the link is followed as usual.
(() => {
  const form = document.querySelector('[data-model-search]');
  const parts = ['model-notices', 'model-results', 'model-done'];
  const live = document.getElementById('model-live');
  let wait = 0;
  let search = null;

  async function put(response) {
    if (!response.ok) {
      throw new Error(String(response.status));
    }

    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    for (const id of parts) {
      const here = document.getElementById(id);
      const there = page.getElementById(id);
      if (here && there) {
        here.replaceChildren(...there.childNodes);
      }
    }
  }

  function say() {
    const count = document.querySelector('#model-results [data-count]');
    if (live && count) {
      live.textContent = count.textContent;
    }
  }

  const address = () => `${form.getAttribute('action')}?${new URLSearchParams(new FormData(form))}`;

  async function find(url) {
    search?.abort();
    search = new AbortController();
    try {
      await put(await fetch(url, { signal: search.signal }));
      history.replaceState(null, '', url);
      // The message of an earlier change does not belong to a new search.
      document.getElementById('model-notices')?.replaceChildren();
      say();
    } catch (error) {
      if (error.name !== 'AbortError') {
        window.location.assign(url);
      }
    }
  }

  if (form) {
    form.addEventListener('input', (event) => {
      clearTimeout(wait);
      wait = setTimeout(() => find(address()), event.target.type === 'search' ? 200 : 0);
    });
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      clearTimeout(wait);
      find(address());
    });
    // "/" goes to the search, as in a catalog.
    document.addEventListener('keydown', (event) => {
      const field = form.querySelector('input[type="search"]');
      if (event.key === '/' && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) {
        event.preventDefault();
        field.focus();
      }
    });
  }

  document.addEventListener('click', async (event) => {
    const more = event.target.closest('a[data-more]');
    if (!more || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey) {
      return;
    }

    event.preventDefault();
    const before = document.querySelectorAll('#model-results .model').length;
    await find(more.href);
    document.querySelectorAll('#model-results .model button')[before]?.focus();
  });

  document.addEventListener('submit', async (event) => {
    const change = event.target.closest('form[data-keep]');
    if (!change) {
      return;
    }

    event.preventDefault();
    const model = change.closest('[data-model]')?.dataset.model;
    const button = change.querySelector('button');
    button.disabled = true;
    try {
      // The server answers with a redirection to the same search, which fetch follows.
      await put(await fetch(change.getAttribute('action'), { method: 'POST', body: new FormData(change) }));
      const row = [...document.querySelectorAll('#model-results [data-model]')].find((item) => item.dataset.model === model);
      row?.querySelector('button')?.focus({ preventScroll: true });
    } catch {
      button.disabled = false;
      HTMLFormElement.prototype.submit.call(change);
    }
  });
})();
