# Specification: LivingPaper online, for everyone and for classes (platform mode)

**Status:** written on 18 December 2026 (PAPER-142), to be reviewed by the owner. Epic PAPER-141, version 1.0.0. Why:
[decision 0014](../decisions/0014-personal-and-platform-modes.md). Points marked **To confirm by the owner** are proposals, not
decisions; section 12 lists them.

## 1. Goal

Put LivingPaper in production with real users, on the owner's site:

1. **Phase 1, public:** anyone can chat with the characters of the examples, without a key, within a budget the owner pays.
2. **Phase 2, classes:** teachers open classes, choose books, and follow what their students talk about with the characters.

Someone who runs LivingPaper alone keeps the application of today, unchanged.

### Out of scope

A spoiler-free mode, a paid version, teachers adding their own books, portraits and images, students with an e-mail or a password,
students reading their past conversations (see section 12).

## 2. Two modes

One setting chooses the mode (an environment variable; its name is fixed in PAPER-144). Without it, the mode is **personal**.

| | Personal (default) | Platform |
|---|---|---|
| Who | one person, at home | the public, the admin, teachers, students |
| Sign-in | none | admin and teachers: e-mail and password; students: class code, name, 4-digit code; visitors: none |
| Settings, providers, add or delete a book, import | anyone who reaches the app | the admin only |
| Chat | the models of the settings page, all books | visitors: the model for the public, the books offered to the public; students: the model for classes, the books of their class |
| Conversations | not stored | stored (section 5) |
| Budgets | none | per day for the site, per visitor, per class (section 6) |
| Safety rule in the chat prompt | yes | yes |
| Kill switch | no | yes (section 7) |
| E-mails | none | invitations and password reset (phase 2) |
| Database | a SQLite file in `data/`, created by itself, only if a feature needs it | a database on the owner's SQL Server |
| Interface | French and English, a visible switch | French and English, a visible switch |

Personal mode must behave exactly as today: every current test passes without change, and `docker compose up` stays enough.
**The README keeps personal mode first.**

The database is reached through SQLAlchemy behind ports of `application`, with Alembic migrations run at start (PAPER-143). Books,
examples, prompts and `settings.json` stay files.

## 3. Roles

| Role | How they get in | Sees | Can do |
|---|---|---|---|
| **Admin** (the owner) | an account created by a command on the server (e.g. `livingpaper create-admin`), then e-mail + password | everything: settings, books, budgets, spending, **all conversations** (public and students), alerts, teachers, classes | providers and keys, the model for the public and the model for classes, add/delete/import books, which books are offered to the public and to classes, budgets and prices, approve or refuse teacher requests, disable/enable a teacher, send a password reset |
| **Teacher** | a public "I am a teacher" form (name, e-mail, school), approved by the admin, then an e-mail invitation to set a password | their own classes only: students, their codes, their conversations, summaries, alerts, the spending of each class | create several classes, choose books among those the admin offers to classes, close or reopen a class, create students in advance, give a new code to a student, rename or remove a student, ask a summary of a conversation, delete a conversation or all of a student's |
| **Student** | the class code + first name and initial + a personal 4-digit code (section 4) | the books of their class only, and the conversation they are having | chat with the characters of those books, with the model for classes |
| **Visitor** | nothing: a random visitor id in a cookie | the examples (and other books the admin offers to the public) | chat with their characters, with the model for the public |

Rules for every role:

- A visitor, a student or a teacher never sees a key, the settings, the prompts or an admin page.
- A teacher never sees another teacher's class.
- The admin account is not also a teacher account: the admin reads everything already, and to try the teacher pages the admin
  creates a teacher account with another e-mail. (Simplest; **to confirm by the owner**.)
- Passwords are hashed with Argon2; sessions are kept on the server, in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie; every form
  keeps the CSRF token of today; sign-in, the student code and the forms are rate-limited (PAPER-144, PAPER-154).

## 4. Students: joining a class

The open point of the epic: students join by themselves with a first name and the class code, and the teacher can also create
students in advance. **The proposed rule below is to confirm by the owner.**

### The rule: one entry page, the name decides

A student is a **name in a class** (first name + initial of the family name, e.g. "Julie M.") with a **personal 4-digit code**.
Two names are the same when they differ only by upper/lower case, accents or spaces ("julie m", "Julie  M." and "Julie M" are one
name). The entry page asks for the **class code** and the **name**, then:

1. **The name is new in the class** → the student is created, gets a 4-digit code shown on the screen ("Write it down: you need
   it to come back"), and starts chatting.
2. **The name already exists** → the page asks for the student's 4-digit code. Right code → in. Wrong code → "Wrong code"; after
   5 wrong codes for this name, entry with this name waits 15 minutes. The page also says: "If this is not you, add a letter to
   your initial (Julie Ma.) or ask your teacher."

**A student created in advance by the teacher is case 2.** The teacher types the names, each student gets a code at once, and the
teacher hands out the codes (the class page can be printed: one line per student with name and code). On the first day the
student types the class code and the name, and is asked for the code the teacher gave. Nothing else differs: there is no
"unclaimed" state, so nobody can take a pre-created student's place by typing the name first.

Both ways mix freely in one class: a teacher can create half the class and let the others join by themselves.

### What the teacher can do with students

- See the list of students with their codes (codes are kept so the teacher can read them; they are protected by the rate limit,
  not by secrecy).
- **Give a new code** (the old one stops working at once), for a forgotten code.
- **Rename** a student (typo, two Julie M.) and **remove** a student (their conversations are deleted with them).
- **Stop new students from joining** the class (a switch on the class, on by default): once everyone is in, a class code that went
  around cannot let a stranger in. Students already in keep their access. (**To confirm by the owner**; without it, only closing
  the class protects it, which cuts everyone.)
- **Close** the class: nobody gets in, students already signed in are signed out at their next message. **Reopen** gives back
  access with the same codes.

### Class codes

A class code is 6 characters, letters and digits without look-alikes (no O/0, I/1), e.g. `K7M4QX`, unique on the site. The
teacher can ask for a new class code (the old one stops working for new entries; students already in keep their access). A
student's session lasts 30 days on the same device; after that, the name and code are asked again.

## 5. Data kept, and for how long

Nothing below exists in personal mode, except what a feature of personal mode needs. Book text and chat messages are never
written to logs, in any mode.

| Data | Kept | Deleted | Who reads it |
|---|---|---|---|
| Admin account (e-mail, password hash) | while it exists | by a command | — |
| Teacher request (name, e-mail, school) | until the admin decides | at once if refused; becomes the account if approved | admin |
| Teacher account (name, e-mail, school, password hash) | while it exists; a disabled account is kept | by the admin, on request (privacy page) | admin |
| Class (name, books, code, budget, state) | while it exists, open or closed | with the teacher's account | teacher, admin |
| Student (name in the class, 4-digit code) | while the class exists | by the teacher; automatically 1 year after their last message (**to confirm by the owner**) | teacher, admin |
| Student conversation (book, character, messages, dates) | **1 year after its last message** | automatically, or earlier by the teacher (one conversation or all of a student's) | teacher of the class, admin |
| Summary of a conversation | with its conversation | with its conversation | teacher, admin |
| Public conversation (visitor id, book, character, messages, dates) | **no time limit** for now; a line under the chat says so | by the admin, on request (privacy page) | admin |
| Visitor id (random, in a cookie) | in the browser, 1 year | when the visitor clears cookies | — |
| IP address, for the visitor budget | only as a keyed hash (HMAC with a secret of the server), never in clear | after 30 days (**to confirm by the owner**) | — |
| Cost of each message (tokens, price, budget it counts in) | for the spending pages | never with text: when a conversation is deleted, its cost lines stay without its messages | admin; a teacher for their classes |
| Kill switch alert (the message, the reason, the conversation) | with its conversation | with its conversation | admin; the teacher for their class |
| Backups of the database and of `data/` | every night, 30 days (**to confirm by the owner**) | the oldest each night, so deleted data leaves the backups after 30 days | admin |

Visitors and students are told what is kept on the privacy page (section 9) and by a short line under the chat.

## 6. Budgets

The cost of each chat message is computed from the tokens the provider reports and the price of the model (prices editable by
the admin), and stored (PAPER-147). Calls that are not a reply also count: the kill switch judgement (section 7), the search query
of the passages, a summary (section 8).

| Budget | Default | Counts | When spent |
|---|---|---|---|
| Site, per day | 1 USD | every call made for visitors | the public chat is off for everyone until the next day |
| Visitor, per day | 0.10 USD | the calls of one visitor, by visitor id **and** by IP hash (the larger of the two counts) | the chat is off for this visitor until the next day |
| Class, per calendar month | 2 USD | every call made for the students of the class, and the summaries | the chat is off for the class until the 1st of next month; the teacher sees it on the dashboard |

- The admin edits the three amounts, and the amount of one class.
- A day is a day in Europe/Paris time, a month a calendar month (**to confirm by the owner**; the per-visitor budget is per day so
  that a visitor can come back the next day, **to confirm by the owner**).
- The budget is checked **before** a message; a message that starts under the budget is finished, so a budget can be passed by the
  cost of one message.
- "Off" means a calm message in the chat, in the user's language ("The characters are resting for today. Come back tomorrow."),
  never an error page. The rest of the site keeps working.
- Class chats do not count in the site budget, and visitors do not count in any class budget.
- The admin spending page shows today, each day, each visitor (by visitor id) and each class.

## 7. Safety

### A rule in the chat prompt, in every mode

The default chat prompt gets a rule to stay appropriate for a young audience (PAPER-148). As for any change of a default prompt,
the hash of the previous default goes to `replaced_defaults.py`, so a prompt the user edited is never overwritten.

### The kill switch, in platform mode

Each message of a visitor or a student is judged before the character answers. A **seriously harmful** message (self-harm or
suicide, violence against someone, sexual content involving minors, and the other cases fixed in PAPER-148) **blocks the
conversation**:

- the character does not answer; the user sees a calm message with where to find help (in France: 3114 for suicide prevention, 119
  for children in danger; the numbers are in the translation files);
- the conversation cannot go on; a new conversation can be started (**to confirm by the owner**);
- an **alert** is stored with the message, the reason and the conversation: the admin sees all alerts on an admin page; for a
  student, the teacher sees it **in red at the top of the dashboard** (phase 2).

How a message is judged (a call to a small model, a moderation endpoint, a list of words) is decided in PAPER-148 with its cost;
the cost counts in the budget of the visitor or the class. A judgement that fails (provider down) lets the message through and
logs the failure without the text: the prompt rule still applies.

## 8. Teacher dashboard (phase 2)

Per class: the students, then for each student their conversations by character, with the full text (PAPER-155).

- **Summarize** on a conversation: an AI summary ("talked about...") made **only on that click**, then kept; asking again after new
  messages makes a new one. Its cost counts in the class budget.
- Kill switch alerts in red at the top.
- Delete a conversation, or all of a student's.
- The spending of the class this month, and whether its chat is off.

## 9. E-mails and privacy page

### E-mails (phase 2)

Sent through an e-mail port and an SMTP adapter (Brevo by default, any SMTP server works), with the SMTP settings in environment
variables never committed (PAPER-151). Texts in French and English, from translation files, in the language of the person.

| E-mail | To | Link |
|---|---|---|
| Invitation | a teacher whose request was approved | to set a password; single use, valid 7 days; the admin can send a new one |
| Password reset | a teacher who asked, or whom the admin sent it to | single use, valid 1 hour |

The page "forgotten password" always answers the same thing, whether the e-mail exists or not. No e-mail is sent to the admin for a
new request, and none to a refused teacher (**to confirm by the owner**): requests wait on the admin page. Students never get an
e-mail. Tests never send a real e-mail.

### Privacy page

A public page, in French and English, linked in the footer of every page in platform mode (PAPER-150). It says, simply:

- who runs the site and how to reach them (an address for privacy requests, set in the configuration, not in the repository);
- what is kept, for whom, and how long (section 5): public conversations with no time limit, student conversations 1 year,
  that **the admin can read every conversation** and a teacher those of their classes;
- that messages are sent to an AI provider to get the answer (which one, set by the admin);
- the kill switch and what it does;
- the cookies (session, visitor id, language), all needed for the site to work: no tracking, no advertising;
- how to ask for access or deletion (a teacher for their students, a visitor with the date of their conversation);
- that students are often minors, that their name is only a first name and an initial, and that no e-mail is asked of them.

## 10. Production (end of phase 1)

On the owner's VPS (PAPER-150): Docker Compose behind the existing Caddy (Docker network `edge`, HTTPS by Caddy), a new domain name,
the current address kept. The application reaches SQL Server through an internal Docker network, never a public port. GitHub
Actions deploys each release automatically, with the secrets in GitHub only. Nightly backups of the database and the data volume,
with a copy on another machine; a restore is tested once.

## 11. Phases and tickets

| Ticket | Phase | What it does |
|---|---|---|
| PAPER-142 (1/15) | 1 | This specification, decision 0014, AGENTS.md |
| PAPER-143 (2/15) | 1 | The database: SQLAlchemy, Alembic, SQLite in personal mode, SQL Server online |
| PAPER-144 (3/15) | 1 | The mode setting, the admin created by a command, sign-in and sign-out, admin-only pages |
| PAPER-145 (4/15) | 1 | Visitors chat with the examples; the model for the public and the model for classes; the books offered |
| PAPER-146 (5/15) | 1 | Stored conversations, the admin page to read them |
| PAPER-147 (6/15) | 1 | Cost of each message, the three budgets, the spending page |
| PAPER-148 (7/15) | 1 | The safety rule in the prompt and the kill switch with its alerts |
| PAPER-149 (8/15) | 1 | French and English, the visible language switch |
| PAPER-150 (9/15) | 1 | Production on the VPS, automatic deployment, nightly backups, the privacy page. **End of phase 1** |
| PAPER-151 (10/15) | 2 | Sending e-mails: invitation, password reset |
| PAPER-152 (11/15) | 2 | Teacher accounts: request form, approval, invitation, admin page of teachers |
| PAPER-153 (12/15) | 2 | Classes: several per teacher, books, class code, closing, monthly budget |
| PAPER-154 (13/15) | 2 | Students: entry (section 4), 4-digit codes, students created in advance, 1-year deletion |
| PAPER-155 (14/15) | 2 | Teacher dashboard: conversations, summary on a click, alerts in red, deleting |
| PAPER-156 (15/15) | 2 | Browser tests of the platform, documentation, release 1.0.0 |

## 12. To confirm by the owner

Each point has a proposal in this document; the owner says yes or changes it before the ticket that needs it.

1. **Students joining (section 4)**: one entry page; a new name creates the student and shows a code; an existing name, created by
   the student or in advance by the teacher, asks for the code. Needed by PAPER-154.
2. **Stop new students from joining** a class, a switch on by default (section 4). PAPER-153/154.
3. **A student is deleted 1 year after their last message** (section 5). PAPER-154.
4. **The visitor budget is per day** (0.10 USD a day), and days are in Europe/Paris time (section 6). PAPER-147.
5. **IP hashes kept 30 days** and **backups kept 30 days** (section 5). PAPER-147, PAPER-150.
6. **After a kill switch block, a new conversation can be started** (section 7). PAPER-148.
7. **No e-mail to the admin for a new teacher request, none to a refused teacher** (section 9). PAPER-151/152.
8. **The admin has no teacher role** on the same account (section 3). PAPER-152.
9. **Students do not see their past conversations** in 1.0.0: each visit starts a new conversation, as today. PAPER-154.
