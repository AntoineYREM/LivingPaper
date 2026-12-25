---
name: LivingPaper
description: Chat with the characters of your books, in an illustrated edition.
colors:
  paper: "#ffffff"
  ink: "#17181d"
  ink-soft: "#4d5059"
  ink-faint: "#5f636d"
  wash: "#f1f2f5"
  rule: "#d9dbe0"
  rule-strong: "#7d818c"
  error: "#a3161b"
  error-wash: "#fdf1f1"
  success: "#1a6a37"
  success-wash: "#eff7f1"
  warning: "#7a4f00"
  warning-wash: "#fbf5e6"
typography:
  display:
    fontFamily: "Vollkorn Variable, Iowan Old Style, Palatino Linotype, Palatino, Georgia, serif"
    fontSize: "clamp(2.5rem, 1.6rem + 3.6vw, 4.5rem)"
    fontWeight: 700
    lineHeight: 1.06
    letterSpacing: "-0.02em"
  headline:
    fontFamily: "Vollkorn Variable, Georgia, serif"
    fontSize: "clamp(1.625rem, 1.4rem + 0.9vw, 2.125rem)"
    fontWeight: 700
    lineHeight: 1.06
  body:
    fontFamily: "Vollkorn Variable, Georgia, serif"
    fontSize: "clamp(1.125rem, 1.09rem + 0.15vw, 1.1875rem)"
    fontWeight: 400
    lineHeight: 1.55
  label:
    fontFamily: "Vollkorn Variable, Georgia, serif"
    fontSize: "1.125rem"
    fontWeight: 600
rounded:
  edge: "3px"
  chat: "1.5rem"
spacing:
  "1": "0.25rem"
  "2": "0.5rem"
  "3": "0.75rem"
  "4": "1rem"
  "5": "1.5rem"
  "6": "2rem"
  "7": "3rem"
  "8": "4.5rem"
  "9": "6.5rem"
  gutter: "clamp(1.25rem, 4.4vw, 4.5rem)"
---

# Design System: LivingPaper

## Overview

**Creative North Star: "The Illustrated Edition"**

The words are those of a book, black on white in one strong serif. The pictures are flat plates, printed with the few inks of a
character: a landscape in layers and a person cut out in front of it. The pictures say who is there before a line is read; everything
else stays out of their way.

The owner chose this look in December 2026 (PAPER-168 to PAPER-172), among several mockups. It replaces "The Printed Novel", black and
white only, which had stood since PAPER-16.

**Key characteristics:**
- One family, Vollkorn (variable, SIL OFL), roman and italic. No small capitals, no second typeface.
- White paper, nearly black ink, and 16 palettes. A page is printed with one palette: its buttons and its opening letter take the
  darkest ink of that palette (`--sol`).
- Pictures use the whole width of the screen, without frame, corner or shadow. Words start at the same left margin everywhere.
- A list opens with a heavy rule (3px); its lines are parted by hairlines. No cards, no shadows.

## Colors

- **Neutral** (`tokens.css`): paper, ink, soft and faint ink, wash, rule, and the edge of a control (`rule-strong`).
- **States** (`tokens.css`): red for errors and what destroys, green for done, ochre for warnings. Always with a word.
- **Palettes** (`palettes.css`): one class per palette (`.ink-cobalt`), which gives the inks of the pictures and of the interface.
  `<body>` always has one; a picture, a card or a chat may have its own.

### Named rules
**The Two Files Rule.** Colors are written only in `tokens.css` and `palettes.css`, as `#rrggbb`. Every pair of text and ground reaches
WCAG AA; a test computes it, for the 16 palettes too.

**The Ground Rule.** White words go on `--sol`, and the light ink `--clair` may be used on it. No words go straight on a sky (`--s1` to
`--s3`): it is light by day and dark at night.

**The Word Beside The Color Rule.** A state color is always paired with a word, never color alone.

## Pictures

Nothing is an image file. Two kits of flat shapes draw in the browser: landscapes (`js/landscapes.js`: sky, horizon, subject,
companions, foreground) and characters (`js/figures.js`: head, nose, hair, hat, collar, object...). The scenery of a book names the
pieces (`domain/scenery.py`); `js/drawings.js` draws them; the model picks them at the end
of the analysis; a book without a scenery gets a simple one, always the same.

- **slice**: a piece of the panorama of the book with its character, a tenth of it when there are ten; the slices side by side make
  the `strip` of a book, which keeps its height when there are fewer.
- **portrait**: a wider frame of the same panorama. **scene**: the large picture of a featured character; the three shipped books have
  one drawn by hand (`js/scenes.js`); no page shows it since the plainer home (PAPER-174). **view**: the picture of a page heading. **avatar**: the head in a disc.
- A character keeps its palette, its clothes and its place in the panorama on every page.
- Pictures are decoration: `aria-hidden`, and the page says everything in words. Without JavaScript the sky and the ground stay.
- A picture is drawn when it is about to be seen, and the landscape of a book only once per page.

## Typography

**Vollkorn Variable** for everything (then Iowan Old Style, Palatino, Georgia). Titles are bold (700), tight (-0.02em, 1.06) and
large; body text is 18 to 19px on 1.55, at most 66ch wide (tested at 60 to 75); labels and buttons are semi-bold (600). Italic is for
what a character says and for a title inside a sentence. Figures are lining, and tabular where they align.

A text that begins something (a profile, a summary) opens with a drop cap (`.dropcap`) in the ink of the page.

## Layout

Pictures and colored bands go from one edge of the screen to the other. Text starts at the gutter, clamp(1.25rem, 4.4vw, 4.5rem); the
working pages stop at 64rem (`--page-width`) and are set on the left, under their title. Spacing is a scale of 8. The head of the site
is one line: the name, the pages, the languages; the current page is underlined. Under 40rem lists and forms are one column.

## Shapes

Buttons, fields and notes have a 3px radius and a visible edge. The chat has its own shapes, those of a messaging application
(`--radius-chat`). No shadow, no gradient on a control, no icon without a word beside it or an accessible name.

## Components

### Language switcher

Shown on every page while the site offers two or more languages (the `LANGUAGES` setting: English and French by default); hidden when it offers one.

In the running head, at the right of the brand: one semi-bold button per language (`EN`, `FR`, then any language added), each carrying its own name as its accessible label ("Français", never translated) and its own `lang`. The current one is underlined and has `aria-current="true"`; the others underline on hover. It is a form that posts to `/Language` (antiforgery token, works without JavaScript) and returns the visitor to the page they were on. Targets are at least 2.75rem. Added with PAPER-13; a row of page links (`.nav`, the current page marked `aria-current="page"`) sits between the brand and the switcher; Settings is there (PAPER-5), the library and examples will join it when those pages exist.

### Buttons
- **Shape:** 3px edge, minimum height 3rem (a finger can hit it), padding 0 1.5rem, label in semi-bold.
- **Primary:** white words on the darkest ink of the page (`--sol`).
- **Quiet:** transparent, edge and words in `--sol`, wash under the pointer. Under the pointer the words of any button are underlined.
- **Danger:** red outline and text, hover fills red. Always says what it destroys in words.
- **Small:** 2.75rem high, 1rem horizontal padding. **Disabled:** wash ground, hairline border, faint text, not-allowed cursor.
- **Focus:** the global 3px outline, 3px offset. Transitions 120ms, ease-out, color only.

### Inputs / Fields
- Label above in semi-bold, optional hint in faint ink below, error in red 600 below that. Control: paper ground, 1px control-edge border, 3px edge, min 3rem, hover darkens border to ink.
- **Invalid** (`aria-invalid="true"`): red border plus 1px inset red, with the error sentence; never color alone. **Disabled:** wash ground, faint text.
- Fieldset: 1px hairline frame, semi-bold legend; choice rows at least 2.5rem high. Forms are capped at the measure.

### Alerts
- Plain note: one control-edge hairline, transparent. Error, success, warning: same shape with a tinted ground, state-colored border and a semi-bold title in the state color that names the state.

### Lists of books (`.books`, PAPER-169)
- A 3px rule on top, hairlines between. Each line: the title in large bold letters with what is said of it, and the `strip` of the ten
  characters beside it (under it on a phone). For a visitor or a student the whole line is one link. In the library a book that is not
  done has no strip: its status (ready in green, failed in red, always in words), its progress and its actions take the whole line.

### A book (`.frieze`, `.cast`, PAPER-169)
- The title in the largest letters, the warning of spoilers beside it, then the frieze from one edge of the screen to the other: the ten
  characters side by side in one panorama, each in its own palette over its name. Each one is a link to its chat (to its profile
  when the chat is off). On a phone the frieze is pushed sideways with the finger.
- Then the characters (`.cast`): a portrait, the name, a line the character says (italic, between the quotation marks of the
  language), the description, "Profile" and "Chat" in the ink of the character. What the book is about stands on their left on a
  large screen, and after them on a phone.

### A character (`.poster`, PAPER-169)
- A band in the darkest ink of the character: the way back, the name, the role, a line it says and the chat button, beside its picture.
  The page takes the palette of the character (buttons, drop cap).

### Home (`.invites`, `.invite`, `.steps`, PAPER-159, PAPER-174, PAPER-175)
- The title says what one does here, and one sentence says that an AI answers, that it has read the book, and that nothing is asked.
  Under the characters, three short steps between hairlines, then the warning about the ending.
- Three characters side by side on paper, each the start of a conversation: a round portrait, the name, the book, then two bubbles of
  the chat. The gray one is the first line of the character (its description when it has none). The dark one, in its ink, is a
  question: one link that opens the chat and sends it (`?question=1`, the first idea of the chat). Under it, a quiet link opens the
  chat with nothing sent. On a phone the three are one under the other. The owner found the three large pictures that stood here
  too busy. Below: all the books, then a band to enter a class (`.class-band`).

### The head of a working page (`.page-head`, PAPER-171)
- Every other page opens with a band in the darkest ink of its palette: the way back, the title, one sentence, and beside them the
  picture of someone at work (`draw.page_head`). On a phone the picture keeps a third of the width. The page takes that palette.
- The pictures are fixed (`_HEADS` in `web/drawings.py`), one per kind of page, so the place is known at a glance: a reader by the fire
  (library), a traveler (add), a mechanic (settings), a lighthouse keeper (admin), a teacher with books, a child with a school bag
  (class), someone with a key (sign-in and passwords), scales (privacy), a lantern (errors).
- Under the head the page stays plain: lists, forms and figures carry no picture.
- A conversation read again by a teacher or the admin (`.transcript`) keeps the bubbles of the chat, in a hairline frame, with the names.

### Conversations of a student (`.talks`)
- One line each: the head of the character in a disc, its name, the book and the first words, the date. The line is one link.

### A class (`.roll`, `.big-code`, PAPER-160, PAPER-161)
- A code to copy by hand (a class, a student) stands in a double ink rule, in display size with lining figures (`.big-code`). The students are a roll (`.roll`): one line each, the name, when they last wrote (or "online" in green), the code; under 40rem the second fact goes under the name. What few people need unfolds from a line of text (`.more`, a native `<details>`).

### Settings (PAPER-111)
- One page. "Who does what" (`.roles`): one line per use, set like a line of contents (name, the model in bold over its provider in faint italic), a note of what it needs, and a quiet button at the end of the line that unfolds the list to choose from (`.picker`, a native `<details>`: one button per model, so it works without script; `settings.js` adds a search, the arrows and Escape). An empty use that matters says so in ochre, in words. Under 40rem the model falls under the name.
- "Providers" (`.providers`): name, address and state of the key, "Browse models", the kept models (`.kept`) with a semi-bold tag per use and a "Remove" button, then "Replace the key" and "Delete the provider", both confirming disclosures. Connecting one: the presets as links side by side (`.presets`, the current one framed in ink), then only the fields it needs. One ink button per screen.

### The models of a provider (PAPER-112)
- A page of its own: a search over a rule that stays at the top (`.model-search`; not under 40rem), the kinds as joined radio buttons whose chosen one has a thick rule (`.segments`), "Free only". Each model (`.model`): name in bold with the words found underlined (`mark`), what it can do, context, price and id in faint ink, and "Keep" / "Kept" (wash and ink frame when kept). Thirty at a time, then "Show 30 more". The way out stays at the foot (`.done`) with the number kept. Without script the search has its button and "Show more" is a link.

### A book in the list (`.entry__problem`, `.entry__warning`, `.entry__actions`)
- Under the title: the status tag and, beside it, the progress in words ("3 of 12 parts read"). What went wrong is a paragraph with a left rule in the proofreader's red (`.entry__problem`), a warning (parts left out) one with a neutral rule (`.entry__warning`); neither relies on color, the sentence says it. The actions (Retry, Delete) sit in a row (`.entry__actions`): Retry is a small ink button, Delete the confirming disclosure below. While a book waits or runs, the list refreshes every 5 seconds (`static/js/books.js`, small vanilla script); it never replaces the list under an open confirmation or a focus, and without the script a reload shows the same thing. Added with PAPER-8.

### Pages of the library, of a book and of a character (PAPER-9)
- The library is the contents list (`.contents`): title as a link, status in semi-bold (green when ready, proofreader's red when failed or interrupted), then the progress sentence, the 4px `.progress` bar while it runs, the file and counts, and the actions (Open, Retry, Delete). With books, "Add a book" (ink) and "Import a book" (quiet) sit at the top of the page, under the tagline. An empty library is the `.empty` block (PAPER-100): with examples, "Meet a character first." and one ink button, "Try an example", with "Add a book" and "Import a book" as quiet buttons under it, all centered; with no example, "Your library is empty." and the Add button. A page that belongs to another opens with a `.crumb` line above the title that goes back: semi-bold of 1.125rem, a 44px target, close to its title (PAPER-48). On a finished book and on a sheet, the spoiler warning is one quiet line right under the title (`.spoilers`, its first word in semi-bold), before any text that could give the ending away; there is no boxed note. The page of a book opens on the cast of a play (`.cast`): the name in semi-bold as a heading, a quiet "Chat" button and a "Profile" link beside it, the italic note under them on the whole width (under 40rem: name, note, actions); then "About the book" (summary, facts, export) and, for an example, its read-only note with a quiet "Add to my library". The sheet of a character is a title, the spoiler line, the ink button "Chat with ...", the short description as lead, the profile as `.prose` with a drop cap on the first paragraph (one paragraph per line of the profile), the same button, quiet, and the edit form below a rule. One ink button per screen. With no model to chat, one note with a link to the settings stands for the chat buttons. A request that cannot be answered shows the `Error` page (the `.empty` block), with its status kept: "Page not found" for a missing book, character or address; "This form has expired" with "Reload the page" for a form whose token is no longer valid; "Something went wrong" for the rest, with no detail of an exception (PAPER-37). A refused form (settings, sheet) opens on a summary at the top (`_ErrorSummary`: a red alert with a title, what is wrong and "Go to the field to correct"), which takes the focus without script; the field is marked in error and says so under itself.

### Before a book is sent (PAPER-102)
- On "Add a book", a plain note (`.alert`, no state color) titled "Before you add it" sits above the button: the name of the analysis model in italic, that the analysis takes minutes and uses tokens, and, when one is chosen, the model for vectorization that receives the text too. With analysis off, the warning at the top stands instead. The hint of "Replace" says everything that is deleted, and when.

### The analysis as a table of contents (`.toc`, PAPER-104)
- On the page of a book that is not done: the status as the h2, then one chapter per step (roman numeral, title, state in semi-bold): Reading the book (n of m), Meeting the characters, Writing their profiles (n of m), Telling the story (at work along with the profiles), and Preparing the passages with a model for vectorization. The dotted leader is the progress: faint dots for the step, ink dots for what is done (red where it stopped). The step at work has a bold title and a note in italic. Under 40rem the leader takes its own line. A failed or interrupted book shows what went wrong and Retry above the list; a waiting one says that books are analyzed one at a time.
- **One of the motions of the application**: the dots of a step at work walk towards its figure (`toc-walk`, 900ms, linear). It says that the analysis goes on, it is not decoration. Only under `.js` and `prefers-reduced-motion: no-preference`; it stops when the page cannot be refreshed (`.is-stale`). A test allows this animation and no other. The refresh updates the nodes in place so the motion never starts again.

### Confirming a deletion (`.confirm`)
- A native `<details>`: its `<summary>` is a small danger button ("Delete"), which unfolds a warning and the confirming button ("Confirm the deletion"), set off by a red rule on the left. No script and no browser dialog; keyboard and screen readers get it for free. The summary carries an accessible label that names what is deleted. Added with PAPER-5 (`/Settings`).

### Chat (`css/chat.css`, PAPER-170, PAPER-173)
- A plain messaging page on paper, as high as the screen; only the conversation scrolls (`.chat__window`). The owner found the first
  version, with the character at a table in the landscape of its book, too busy (PAPER-173): nothing is drawn behind the messages. The
  character is its round portrait, in the head and in the list of the characters. The line under its name says what it does: it
  listens while the reader writes, then it writes.
- One color, the darkest ink of the character (`--sol`): the bubbles of the reader (white words on it) and Send. The bubbles of the
  character are the same ink at 8% on paper, with words in ink, one bubble for each line of its reply. Hairlines part the head, the
  conversation, the field and the list. What the site says (closed, interrupted) is a soft line, never a bubble.
- The conversation and the field are one column of 44rem, in the middle.
- Before the first message (`data-phase="opening"`), the first line of the character is written larger, its second as a bubble,
  then three ideas of a message; an idea is sent at once. Afterwards the button "Ideas" shows those that are left. A book without
  first words shows the description of the character and three general questions.
- The other characters of the book stand on the left with their heads; under 73.7rem they are in a drawer (Escape closes it). The name
  opens what there is to know of the character. A link that leaves asks first, in the page, when the talk would be lost.
- When the keyboard of a phone opens (`data-keyboard`, measured by `chat.js` on the part of the page that is seen, since Safari does
  not shrink the page), the head and the field get shorter.
- A conversation closed by the site: the field gives its place to the two numbers to call and to "New conversation".
- The field is one line (`--control-height`), grows with its text up to 9rem, then scrolls; Send stays on the screen.
- Motion, only without `prefers-reduced-motion`: the dots of a reply on its way (`chat-dots`).

### Chat on a small screen and empty conversation (PAPER-43)
- The head is one line (`.chat-head`), over the thick rule of a running head: "Back" (a 44px target, named in full for a screen reader), the name of the character in semi-bold (the h1), the title of the book in faint italic. The running head of the application is hidden (only when JavaScript runs: without it there is no chat and the menu stays). When chat is off, the page keeps its menu, crumb and large title.
- The composer: one line (`--control-height`) that grows with its text up to 9rem, then scrolls; no resize handle (`field-sizing: content`, and `chat.js` measures where the browser lacks it). The visible label stays. The hint about Enter is hidden under 40rem.
- The conversation window (`.chat__window`) holds the log. While there is no message it shows the introduction (`.chat__intro`): the spoiler warning in one line, the short description of the character in soft italic (smaller under 40rem), three openings (`.chat__starter`: quiet buttons in sentence case, aligned left) and the sentence saying the conversation is not saved. An opening is sent as soon as it is chosen, and leaves the field as it is.

### Chat
- A column of boxed turns, max 66ch. The character's turn: hairline box, left, speaker name in faint semi-bold above. The reader's turn: right, wash ground and lighter hairline. A pending turn: same box, dashed, italic soft ink, in words, no animation. The composer is sticky at the foot: field plus Send, top hairline, paper ground; Send is the only ink slab on the screen. Decided by the owner on 2026-11-11 after reviewing /Design on phone and computer: boxed turns, the familiar messaging pattern, are kept (a play script was considered).

### Empty state
- Centered, italic 1.8125rem title and soft ink text. No illustration.

### Drop cap
- `.dropcap::first-letter`: 4.9em, bold, floated left, in `--sol`. Only where a text begins something.

## Do's and Don'ts

### Do:
- **Do** write colors in `tokens.css` and `palettes.css` only, and keep every text pair at WCAG AA or better.
- **Do** give a character the same palette everywhere, and let it color the page that is about it.
- **Do** pair every state color with a word, and say what a destructive action destroys.
- **Do** keep a visible `:focus-visible` outline (3px, in the ink of the text) on everything focusable, and support
  `prefers-reduced-motion`.
- **Do** give every field a visible label, and serve everything (font, drawings) from the application.

### Don't:
- **Don't** add dark mode, shadows, cards, a second typeface or small capitals.
- **Don't** put words on a picture, or use a picture to say something that the words do not say.
- **Don't** animate for decoration. The motions allowed are listed in a test (`tests/web/test_design_system.py`).
- **Don't** remove an outline, or use `rule` as the only mark of a control (use `rule-strong`).
- **Don't** load anything from a CDN or an external host.
