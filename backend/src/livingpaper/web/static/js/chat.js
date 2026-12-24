// The chat with a character. In personal mode the conversation lives in this page only: leaving it ends the conversation.
// Each message is sent with the whole conversation (POST, JSON); the reply comes back as NDJSON, one JSON object per line,
// and is written into its box as it arrives (a reply that stops halfway stays there, said to be interrupted):
//   {"type":"text","text":"..."}  a piece of the reply   {"type":"error","code":"..."}  it stopped   {"type":"done"}  complete
// What is shown comes from the page (chat-texts); nothing is written as HTML: texts go in with textContent.
(() => {
  const root = document.getElementById('chat');
  const textsNode = document.getElementById('chat-texts');
  if (!root || !textsNode) {
    return;
  }

  const texts = JSON.parse(textsNode.textContent);
  const view = document.getElementById('chat-window');
  const intro = document.getElementById('chat-intro');
  const log = document.getElementById('chat-log');
  const form = document.getElementById('chat-form');
  const field = document.getElementById('chat-message');
  const sendButton = document.getElementById('chat-send');
  const jump = document.getElementById('chat-jump');
  const status = document.getElementById('chat-status');
  const ideas = document.getElementById('chat-ideas');
  const talk = document.getElementById('chat-talk');
  const errorBox = document.getElementById('chat-error');
  const errorText = document.getElementById('chat-error-text');
  const token = root.querySelector('input[name="__RequestVerificationToken"]').value;
  const messages = [];
  const historyNode = document.getElementById('chat-history');
  const history = historyNode ? JSON.parse(historyNode.textContent) : [];
  // Names this conversation for the traces of the server (32 hex digits). In platform mode the server stores it and the page keeps it.
  let conversationId = root.dataset.conversationId || Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, '0')).join('');
  const kept = root.dataset.kept === '1';
  // A student finds the conversation again on the site: leaving loses nothing, so nothing is asked.
  const foundAgain = root.dataset.foundAgain === '1';
  let busy = false;

  // ---- The character ----

  // Its pose says what it is doing: wait, listen (the reader writes), write, answered (for a while).
  const role = status.textContent;
  let resting;
  const pose = (state) => {
    clearTimeout(resting);
    root.dataset.state = state;
    status.textContent = 'closed' in root.dataset ? texts.closed : { write: texts.isWriting, listen: texts.listens }[state] || role;
    if (state === 'answered') {
      resting = setTimeout(() => pose(field && field.value ? 'listen' : 'wait'), 6000);
    }
  };

  const figure = document.getElementById('chat-figure');
  const place = document.getElementById('chat-place');
  const drawScene = () => {
    const { Drawings, Kit } = window;
    Drawings.draw(figure);
    Drawings.draw(place);
    // A tall hat or long ears: the head is measured, so the small picture of a phone holds it.
    const size = JSON.parse(figure.dataset.figure).taille || 1;
    const head = figure.querySelector('.nuque').getBBox();
    const top = 428 * (1 - size) + size * (188 + head.y);
    root.style.setProperty('--frame', Math.round(Math.max(424, 466 - top)));
    // A skin of nearly the ink of the sun would vanish in front of it.
    const palette = [...document.body.classList].find((name) => name.startsWith('ink-')).slice(4);
    const inks = ['a', JSON.parse(figure.dataset.figure).peau || 'sol'].map((ink) => Kit.couleur(palette, ink));
    if ([1, 3, 5].every((at) => Math.abs(parseInt(inks[0].slice(at, at + 2), 16) - parseInt(inks[1].slice(at, at + 2), 16)) < 60)) {
      figure.style.setProperty('--moon', 'var(--toit)');
    }
  };
  drawScene();
  window.matchMedia('(max-width: 51rem)').addEventListener('change', () => {
    place.replaceChildren();
    window.Drawings.draw(place);
  });

  const errorTitle = errorBox.querySelector('.alert__title');

  const clearError = () => {
    errorBox.hidden = true;
  };

  // One paragraph per line of text: a text is never read as HTML.
  const setText = (box, text) => {
    box.replaceChildren(...text.split('\n').filter((line) => line.trim() !== '').map((line) => {
      const paragraph = document.createElement('p');
      paragraph.textContent = line;
      return paragraph;
    }));
  };

  // The conversation scrolls inside its own window (PAPER-42). It follows the end of the talk while the reader is at the
  // end; a reader who went up to read is left alone, and a button takes them back to the latest message.
  let follow = true;
  const empty = () => log.childElementCount === 0;
  const atEnd = () => view.scrollHeight - view.scrollTop - view.clientHeight < 48;
  const showJump = () => {
    jump.hidden = follow || empty();
  };
  const reveal = (force) => {
    // An empty conversation is read from its top, unless an error was added at its end.
    if (follow && (force || !empty() || !errorBox.hidden)) {
      view.scrollTop = view.scrollHeight;
    }

    showJump();
  };

  // The error is the last thing of the conversation (PAPER-101): it never pushes the field out of the screen.
  const showError = (text, title) => {
    errorTitle.textContent = title || texts.errorTitle;
    errorText.textContent = text;
    errorBox.hidden = false;
    reveal();
  };

  view.addEventListener('scroll', () => {
    follow = atEnd();
    showJump();
  });

  // The ideas (PAPER-43) are there as long as no message is; then a button shows them again.
  const close = () => {
    form.hidden = true;
    document.getElementById('chat-hint').hidden = true;
    showIdeas(false);
  };
  const showIdeas = (shown) => {
    intro.hidden = !shown;
    if (ideas) {
      ideas.setAttribute('aria-expanded', String(shown));
    }
  };
  const showIntro = () => {
    root.dataset.phase = empty() ? 'opening' : 'talk';
    showIdeas(empty() && field !== null);
  };

  // The field is one line high and grows with its text (PAPER-43). Where the style sheet cannot do it (field-sizing), the
  // height is measured here; the style sheet still caps it, and the text then scrolls inside the field.
  const sizesItself = CSS.supports('field-sizing', 'content');
  const fit = () => {
    if (!sizesItself) {
      field.style.height = 'auto';
      field.style.height = `${field.scrollHeight + field.offsetHeight - field.clientHeight}px`;
    }
  };

  const write = (text) => {
    field.value = text;
    fit();
  };

  if (field) {
    field.addEventListener('input', () => {
      fit();
      reveal(); // The window got shorter: keep its end in view.
      if (!busy) {
        pose(field.value ? 'listen' : 'wait');
      }
    });
    ideas.addEventListener('click', () => {
      const shown = intro.hidden;
      showIdeas(shown);
      if (shown) {
        follow = true;
        reveal(true);
      }
    });
  }

  for (const starter of intro.querySelectorAll('.chat__starter')) {
    starter.addEventListener('click', async () => {
      // An idea is sent at once; what was being written in the field stays there. Once answered, it is not offered again.
      if (busy) {
        return;
      }

      if (await send(starter.textContent)) {
        starter.remove();
        ideas.hidden = intro.querySelector('.chat__starter') === null;
      }
    });
  }

  jump.textContent = texts.jump;
  jump.addEventListener('click', () => {
    follow = true;
    reveal();
    (field || view).focus();
  });

  // A short line under the message it concerns.
  const addNote = (item, text) => {
    const note = document.createElement('p');
    note.className = 'message__note';
    note.textContent = text;
    item.append(note);
  };

  // Leaving ends the conversation, and nothing brings it back (PAPER-101): once something is shown, a link that leaves (the way back,
  // another character, a new conversation) asks in the page, and closing or reloading the page makes the browser ask.
  const question = document.getElementById('chat-leave');
  const stay = document.getElementById('chat-stay');
  const go = document.getElementById('chat-go');
  let leaving = false;
  let taken = null; // The link that was taken: "Stay" gives it the focus back.

  const closeQuestion = () => {
    question.hidden = true;
    // A link of the drawer is out of sight once the drawer is closed.
    (taken && taken.checkVisibility({ visibilityProperty: true }) ? taken : view).focus();
  };

  root.addEventListener('click', (event) => {
    const link = event.target.closest('[data-leaves]');
    // A click that opens the link elsewhere (new tab or window) leaves this page, and its conversation, as they are.
    if (!link || foundAgain || leaving || empty() || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
      return;
    }

    event.preventDefault();
    taken = link;
    go.href = link.href;
    openDrawer(false);
    openAbout(false);
    question.hidden = false;
    stay.focus();
    reveal();
  });

  stay.addEventListener('click', closeQuestion);
  question.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      closeQuestion();
    }
  });
  go.addEventListener('click', () => {
    leaving = true;
  });
  window.addEventListener('pageshow', () => {
    leaving = false;
  });
  window.addEventListener('beforeunload', (event) => {
    if (!foundAgain && !leaving && !empty()) {
      event.preventDefault();
      event.returnValue = ''; // Older browsers ask only when this is set.
    }
  });

  // ---- The other characters (a drawer where there is no room beside the talk) and what there is to know of this one ----

  const contacts = document.getElementById('chat-contacts');
  const veil = document.getElementById('chat-veil');
  const drawerButton = document.getElementById('chat-contacts-open');
  const drawerClose = document.getElementById('chat-contacts-close');
  function openDrawer(open) {
    if (open === contacts.classList.contains('is-open')) {
      return;
    }

    contacts.classList.toggle('is-open', open);
    veil.hidden = !open;
    talk.inert = open;
    drawerButton.setAttribute('aria-expanded', String(open));
    (open ? drawerClose : drawerButton).focus();
  }
  drawerButton.addEventListener('click', () => {
    openAbout(false);
    openDrawer(true);
  });
  drawerClose.addEventListener('click', () => openDrawer(false));
  veil.addEventListener('click', () => openDrawer(false));
  window.matchMedia('(max-width: 73.7rem)').addEventListener('change', () => openDrawer(false));

  const about = document.getElementById('chat-about');
  const aboutButton = document.getElementById('chat-about-open');
  function openAbout(open) {
    about.hidden = !open;
    aboutButton.setAttribute('aria-expanded', String(open));
  }
  aboutButton.addEventListener('click', () => openAbout(about.hidden));
  document.addEventListener('pointerdown', (event) => {
    if (!about.hidden && !event.target.closest('#chat-about, .chat-head__who')) {
      openAbout(false);
    }
  });
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') {
      return;
    }

    if (contacts.classList.contains('is-open')) {
      openDrawer(false);
    } else if (!about.hidden) {
      openAbout(false);
      aboutButton.focus();
    }
  });

  // The keyboard of a phone is open: the part that is seen gets short. Safari does not shrink the page, so what is seen is followed.
  const seen = window.visualViewport;
  const phone = window.matchMedia('(max-width: 51rem)');
  const keyboard = () => {
    const zoomed = !seen || seen.scale !== 1;
    const height = zoomed ? window.innerHeight : seen.height;
    root.toggleAttribute('data-keyboard', phone.matches && document.activeElement === field && height <= 560);
    if (!zoomed) {
      root.style.setProperty('--visible-height', `${seen.height}px`);
      window.scrollTo(0, 0);
    }
    reveal();
  };
  (seen || window).addEventListener('resize', keyboard);

  const addMessage = (who, text, kind, pending) => {
    const item = document.createElement('li');
    item.className = `message message--${kind}${pending ? ' message--pending' : ''}`;
    const name = document.createElement('span');
    name.className = 'message__who';
    name.textContent = who;
    const box = document.createElement('div');
    box.className = 'message__text';
    setText(box, text);
    item.append(name, box);
    log.append(item);
    showIntro();
    reveal();
    return { item, box };
  };

  // Reads a streamed NDJSON response and calls onEvent for each object as soon as its line is complete. The network delivers
  // bytes in chunks that do not follow the lines (or even the letters): the incomplete end is kept for the next chunk.
  const readLines = async (stream, onEvent) => {
    const reader = stream.getReader();
    const decoder = new TextDecoder('utf-8');
    let pending = '';
    while (true) {
      const { value, done } = await reader.read();
      pending += done ? decoder.decode() : decoder.decode(value, { stream: true });
      const lines = pending.split('\n');
      pending = done ? '' : lines.pop();
      for (const line of lines) {
        if (line.trim() !== '') {
          onEvent(JSON.parse(line));
        }
      }

      if (done) {
        return;
      }
    }
  };

  const turnstileToken = () => {
    const field = document.querySelector('[name="cf-turnstile-response"]');
    return field && 'value' in field ? field.value : '';
  };

  const send = async (text) => {
    busy = true;
    follow = true; // Sending is going back to the talk.
    sendButton.disabled = true;
    clearError();
    pose('write');
    messages.push({ role: 'user', content: text });
    const mine = addMessage(texts.you, text, 'user', false);
    const theirs = addMessage(texts.name, texts.writing, 'character', true);
    let reply = '';
    let failure = null;
    let complete = false;
    let blocked = false;
    let calm = false;
    const notices = [];

    try {
      const response = await fetch(root.dataset.endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', RequestVerificationToken: token },
        body: JSON.stringify({ messages, conversationId, turnstileToken: turnstileToken() }),
      });
      if (!response.ok || !response.body) {
        failure = response.status === 404 ? 'notFound' : response.status === 409 ? 'noModel' : 'refused';
      } else {
        await readLines(response.body, (event) => {
          if (event.type === 'calm') {
            calm = true;
          } else if (event.type === 'text' && calm) {
            reply += event.text;
          } else if (event.type === 'text') {
            reply += event.text;
            theirs.item.classList.remove('message--pending');
            setText(theirs.box, reply.trimStart());
            reveal();
          } else if (event.type === 'notice') {
            notices.push(event.code);
          } else if (event.type === 'error') {
            failure = event.code;
          } else if (event.type === 'done') {
            complete = true;
          } else if (event.type === 'blocked') {
            blocked = true;
          } else if (event.type === 'conversation' && event.id) {
            conversationId = event.id;
            if (kept) {
              const url = new URL(window.location.href);
              url.searchParams.set('conversation', conversationId);
              window.history.replaceState({}, '', url);
            }
          }
        });
      }
    } catch {
      failure = 'network';
    }

    if (!failure && (!complete || reply.trim() === '')) {
      failure = complete ? 'invalidReply' : 'network';
    }

    if (calm && !failure) {
      // The site speaks (a limit, a budget, the robot check), not the character: the message was not taken, so it goes back to
      // the field and out of what is sent next.
      messages.pop();
      theirs.item.remove();
      mine.item.remove();
      showIntro();
      if (field.value.trim() === '') {
        write(text);
      }

      if (window.turnstile) {
        window.turnstile.reset(); // A check serves once.
      }

      showError(reply.trim(), texts.calmTitle);
    } else if (failure) {
      // The message did not get a whole answer: it leaves what is sent with the next one, so the conversation stays
      // consistent, and goes back to the field to be sent again. A part of a reply that was received stays on the page,
      // said to be interrupted (PAPER-101); with nothing received, there is nothing to keep.
      messages.pop();
      if (reply.trim() === '') {
        theirs.item.remove();
        mine.item.remove();
        showIntro();
      } else {
        theirs.item.classList.add('message--cut');
        addNote(theirs.item, texts.interrupted);
      }

      if (field.value.trim() === '') {
        write(text);
      }

      showError(texts.errors[failure] || texts.errors.unexpected);
    } else {
      messages.push({ role: 'assistant', content: reply.trim() });
      // How this reply was written differently.
      for (const code of notices) {
        if (texts.notices[code]) {
          addNote(theirs.item, texts.notices[code]);
        }
      }

      reveal(); // The box has stopped growing: bring its end into view.
    }

    // One more exchange would go past the limit of the conversation: it is over.
    if (blocked || messages.length + 2 > texts.maxMessages) {
      document.getElementById('chat-new').hidden = false;
      leaving = true;
      reveal();
    }

    if (blocked) {
      // The site speaks, not the character, which has left the table.
      theirs.item.className = 'message message--site';
      theirs.item.querySelector('.message__who').remove();
      root.toggleAttribute('data-closed', true);
      document.getElementById('chat-help').hidden = false;
      close();
    } else if (messages.length + 2 > texts.maxMessages) {
      close();
      showError(texts.limit, texts.limitTitle);
    } else {
      sendButton.disabled = false;
      if (question.hidden) {
        field.focus(); // Not while the reader is being asked whether to leave.
      }
    }

    busy = false;
    pose(failure || calm || blocked ? 'wait' : 'answered');
    return !failure && !calm;
  };

  if (!field) {
    pose('wait'); // A closed conversation is only read again.
    follow = true;
    reveal();
    return;
  }

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const text = field.value.trim();
    if (busy || text === '') {
      return;
    }

    write('');
    send(text);
  });

  // Enter sends the message; Shift+Enter starts a new line. Not while an accent or an ideogram is being composed.
  field.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });

  for (const message of history) {
    messages.push({ role: message.role, content: message.content });
    // The page may already hold the stored messages; the script only fills what is missing.
    if (log.childElementCount < messages.length) {
      addMessage(message.role === 'user' ? texts.you : texts.name, message.content, message.role === 'user' ? 'user' : 'character', false);
    }
  }
  showIntro();
  reveal();
})();
