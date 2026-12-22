# Specification: LivingPaper online, for everyone and for classes (platform mode)

**Status:** written on 18 December 2026 (PAPER-142) and reviewed by the owner the same day: every point that was "to confirm" is
decided (section 12). Epic PAPER-141. PAPER-144 to 149 and 151 to 156 are in the code. The owner decided not to set version
1.0.0 yet, and PAPER-150 (production) is not done. Why: [decision 0014](../decisions/0014-personal-and-platform-modes.md). Each
Jira ticket of the epic repeats the decisions it needs, with its acceptance criteria. What the code does not yet do is listed
in section 13.

## 1. Goal

Put LivingPaper in production with real users, on the owner's site:

1. **Phase 1, public:** anyone can chat with the characters of the examples, without a key, within a budget the owner pays.
2. **Phase 2, classes:** teachers open classes, choose books, and follow what their students talk about with the characters.

Someone who runs LivingPaper alone keeps the application of today, unchanged.

### Out of scope

A spoiler-free mode, a paid version, teachers adding their own books, books that are not in the public domain, portraits and
images, students with an e-mail or a password, live updates of the teacher dashboard.

**After 1.0.0 (its own ticket, not created yet):** a **public account** (e-mail and password) that lets a visitor find and continue
their past conversations, with an invitation to create one after 5 messages as a visitor. It is a new role: this specification and
the security rules will be changed for it. In 1.0.0 no invitation is shown.

## 2. Two modes

One setting chooses the mode (an environment variable; its name is fixed in PAPER-144). Without it, the mode is **personal**.

| | Personal (default) | Platform |
|---|---|---|
| Who | one person, at home | the public, the admin, teachers, students |
| Sign-in | none | admin: e-mail, password and a 6-digit code from an authenticator app; teachers: e-mail and password; students: class code, name, 4-digit code; visitors: none |
| Settings, providers, add or delete a book, import | anyone who reaches the app | the admin only |
| Home page | as today | 3 featured characters to talk to at once (section 2.1) |
| Chat | the models of the settings page, all books | visitors: the model for the public, the books offered to the public; students: the model for classes, the books of their class |
| Conversations | not stored | stored (section 5) |
| Budgets | none | per day for the site, per visitor, per class, per month for all classes (section 6) |
| Safety rule in the chat prompt | yes | yes |
| Kill switch | no | yes (section 7) |
| E-mails | none | invitations, password reset, new teacher requests, alerts (section 9) |
| Database | a SQLite file in `data/`, created by itself, only if a feature needs it | a database on the owner's SQL Server |
| Interface | French and English, a visible switch | French and English, a visible switch |

Personal mode must behave exactly as today: every current test passes without change, and `docker compose up` stays enough.
**The README keeps personal mode first.**

The database is reached through SQLAlchemy behind ports of `application`, with Alembic migrations run at start (PAPER-143). Books,
examples, prompts and `settings.json` stay files.

### 2.1 The home page in platform mode

A visitor must be able to try at once (PAPER-145):

- the home page is a choice of **3 featured characters**, picked by the admin among the books offered to the public (with none
  picked, the page takes the first characters of the offered books); one click on a character opens the chat (PAPER-159);
- the other books offered to the public are listed below;
- a visible **Sign in** link, one page for the admin and the teachers: e-mail and password, then the authenticator code on a second
  page for the admin only (PAPER-158); and a **Class** tab for students (section 4);
- "My library" and the settings are hidden from visitors.

Only **public-domain books** (and public-domain translations) are offered online in 1.0.0: the shipped examples and others the admin
adds. The admin page that offers a book says so.

### 2.2 Texts of the analyses in French

The analysis writes the book summary and the character descriptions and profiles in English (portable files, shared examples). In
the interface, a French reader sees the summary and the short descriptions in French (PAPER-164): the translation is made **once** by
the AI, on a click of the admin on the page of the book, and kept in the file of the book (`translations`) and its exports; English
stays the source, and is shown when there is no translation. The shipped examples carry their French texts. The personality profiles
stay in English (section 13).

## 3. Roles

| Role | How they get in | Sees | Can do |
|---|---|---|---|
| **Admin** (the owner) | an account created by a command on the server (e.g. `livingpaper create-admin`), then e-mail + password + a 6-digit code from an authenticator app | everything: settings, books, budgets, spending, **all conversations** (public and students), alerts, teachers, classes | providers and keys, the model for the public and the model for classes, add/delete/import books, which books are offered to the public and to classes, the 3 featured characters, budgets, prices and limits, approve or refuse teacher requests, disable/enable a teacher, send a password reset, delete the account of a teacher |
| **Teacher** | a public "I am a teacher" form (name, e-mail, school), approved by the admin, then an e-mail invitation to set a password | their own classes only: students, their codes, who is online, their conversations, summaries, alerts, the spending of each class | create classes (10 at most), choose books among those the admin offers to classes, close, reopen or delete a class, try a book from a class, create students in advance, give a new code to a student, rename or remove a student, ask a summary of a conversation, delete a conversation or all of a student's |
| **Student** | the Class tab: class code + first name and initial + a personal 4-digit code (section 4) | the books of their class only, and **their own past conversations** | chat with the characters of those books with the model for classes, reread and continue their conversations |
| **Visitor** | nothing: a random visitor id in a cookie | the examples (and other books the admin offers to the public) | chat with their characters, with the model for the public |

Rules for every role:

- A visitor, a student or a teacher never sees a key, the settings, the prompts or an admin page.
- A teacher never sees another teacher's class. A student never sees another student's conversations.
- **There is one admin only**: the command refuses to create a second one (it can reset the password of the existing one).
- The admin account is never a teacher account: the admin reads everything already, and to try the teacher pages the admin creates
  a teacher account with another e-mail.
- Passwords are hashed with Argon2; sessions are kept on the server, in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie; every form
  keeps the CSRF token of today.
- The admin signs in with a **second factor** (TOTP: a 6-digit code from an app such as Google Authenticator or Aegis), with a few
  single-use recovery codes. Teachers have no second factor in 1.0.0.
- **Sessions last** 12 hours for the admin, 30 days for a teacher on the same device, and until the browser is closed for a student
  (section 4).
- **Rate limits:** after 5 wrong passwords or codes for one e-mail or one IP, sign-in waits 15 minutes (PAPER-144); the student code
  as in section 4; the teacher request form and the public chat as in sections 6 and 9.

## 4. Students: joining a class

### The rule: the Class tab, the name decides

In platform mode a **Class** tab is in the menu. A student is a **name in a class** (first name + initial of the family name, e.g.
"Julie M.") with a **personal 4-digit code**. Only a first name and an initial are accepted (a second letter is allowed, "Julie
Ma."); something that looks like a full family name ("Julie Martin") is refused with a message asking for the initial only. Two
names are the same when they differ only by upper/lower case, accents or spaces ("julie m", "Julie  M." and "Julie M" are one name).

The Class tab asks for the **class code** (6 characters) and the **name**, then:

1. **The name is new in the class** → the student is created, gets a 4-digit code shown on the screen ("Write it down: you need
   it to come back"), and starts chatting.
2. **The name already exists** → the page asks for the student's 4-digit code. Right code → in. Wrong code → "Wrong code"; after
   5 wrong codes for this name, entry with this name waits 15 minutes. The page also says: "If this is not you, add a letter to
   your initial (Julie Ma.) or ask your teacher."

The 4-digit code is what stops a classmate from entering under someone else's name and reading their conversations.

**A student created in advance by the teacher is case 2.** The teacher types the names, each student gets a code at once, and the
teacher hands out the codes (a list can be printed: one slip to cut per student, with the address, the class code, the name and the
code). On the first day the
student types the class code and the name, and is asked for the code the teacher gave. Nothing else differs: there is no
"unclaimed" state, so nobody can take a pre-created student's place by typing the name first.

Both ways mix freely in one class: a teacher can create half the class and let the others join by themselves. A class holds
**40 students at most** (editable by the admin).

### Past conversations

Once in, a student sees their conversations by book and character and can **open one to continue it**; the history is given to the
character. The home page of the student, the page of the book and the page of the character offer to continue the last one or to start
a new one (PAPER-160). A conversation blocked by the kill switch (section 7) can be read but not continued.

### Session

A student's session ends **when the browser is closed** (a session cookie, no expiry date), because school computers are shared:
at each lesson the student types the class code, the name and the 4-digit code again.

### What the teacher can do with students

- See the list of students with their codes (codes are kept so the teacher can read them; they are protected by the rate limit,
  not by secrecy), who is **online** and when they last wrote (section 8).
- **Give a new code** (the old one stops working at once), for a forgotten code.
- **Rename** a student (typo, two Julie M.) and **remove** a student (their conversations are deleted with them).
- **Close** the class: nobody gets in, students already signed in are signed out at their next message. **Reopen** gives back
  access with the same codes.

There is **no switch to stop new students from joining** an open class: while it is open, anyone with its code can join, up to the
40-student limit; closing the class is the only protection, and it cuts everyone. The teacher can also ask for a new class code.

### Class codes

A class code is 6 characters, letters and digits without look-alikes (no O/0, I/1), e.g. `K7M4QX`, unique on the site. The
teacher can ask for a new class code (the old one stops working for new entries; students already in keep their access).

## 5. Data kept, and for how long

Nothing below exists in personal mode, except what a feature of personal mode needs. Book text and chat messages are never
written to logs, in any mode.

| Data | Kept | Deleted | Who reads it |
|---|---|---|---|
| Admin account (e-mail, password hash, TOTP secret, recovery codes) | while it exists | by a command | — |
| Teacher request (name, e-mail, school) | until the admin decides | at once if refused; becomes the account if approved | admin |
| Teacher account (name, e-mail, school, password hash) | while it exists; a disabled account is kept | by the admin, with its classes and all they hold (PAPER-162) | admin |
| Class (name, books, code, budget, state, date the teacher ticked "I informed my students") | while it exists, open or closed | by the teacher, with its students, conversations and alerts (PAPER-162), or with the teacher's account | teacher, admin |
| Student (name in the class, 4-digit code) | **1 year after their last message** | automatically, or earlier by the teacher | teacher, admin |
| Student conversation (book, character, messages, dates) | **1 year after its last message** | automatically, or earlier by the teacher (one conversation or all of a student's) | the student, the teacher of the class, admin |
| Summary of a conversation | with its conversation | with its conversation | teacher, admin |
| Public conversation (visitor id, book, character, messages, dates) | **no time limit**; a line under the chat says so | by the admin, on request (privacy page) | admin |
| Visitor id (random, in a cookie) | in the browser, 1 year | when the visitor clears cookies | — |
| IP address, for the visitor budget and the rate limit | only as a keyed hash (HMAC with a secret of the server), never in clear | **after 30 days** | — |
| Cost of each message (tokens, price, budget it counts in) | for the spending pages | never with text: when a conversation is deleted, its cost lines stay without its messages | admin; a teacher for their classes |
| Kill switch alert (the message, the reason, the conversation) | with its conversation | with its conversation | admin; the teacher for their class |
| Backups of the database and of `data/` | every night, **30 days**, with an encrypted copy on online storage | the oldest each night, so deleted data leaves the backups after 30 days | admin |

Visitors and students are told what is kept on the privacy page (section 9) and by a short line under the chat.

## 6. Budgets

The cost of each chat message is computed from the tokens the provider reports and the price of the model, and stored (PAPER-147).
**Prices** are filled in from the provider's model list when it gives them (OpenRouter) and the admin can edit them; a model with no
known price cannot be the model for the public or for classes. Calls that are not a reply also count: the search query of the
passages, a summary (section 8). The moderation call of the kill switch (section 7) is free and counts nothing.

| Budget | Default | Counts | When spent |
|---|---|---|---|
| Site, per day | 1 USD | every call made for visitors | the public chat is off for everyone until the next day |
| Visitor, per day | **0.05 USD** | the calls of one visitor, by visitor id **and** by IP hash (the larger of the two counts) | the chat is off for this visitor until the next day |
| Class, per calendar month | 2 USD | every call made for the students of the class, and the summaries | the chat is off for the class until the 1st of next month; the teacher sees it on the dashboard |
| All classes, per calendar month | **20 USD** | every call made for all classes together | the chat is off for every class until the 1st of next month; teachers see a calm message |

- The admin edits the four amounts, and the amount of one class.
- A day starts at **midnight, Europe/Paris time**; a month is a calendar month in the same time zone.
- The budget is checked **before** a message; a message that starts under the budget is finished, so a budget can be passed by the
  cost of one message.
- "Off" means a calm message in the chat, in the user's language ("The characters are resting for today. Come back tomorrow."),
  never an error page. The rest of the site keeps working.
- Class chats do not count in the site budget, and visitors do not count in any class budget.
- The admin spending page shows today, each day, each visitor (by visitor id) and each class.
- The double count of Groq (its stream sends `usage` in two chunks) is fixed in PAPER-147, so costs are right.

### Against bots

- A **rate limit of 60 messages per hour per IP hash** (editable by the admin; wide enough for a class behind one school address),
  answered by a calm message.
- **Cloudflare Turnstile** (a free "I am not a robot" check) before a visitor's first message and on the teacher request form; the
  token is checked on the server. Its keys come from environment variables; without them (personal mode, tests, a local platform)
  there is no check.

## 7. Safety

### A rule in the chat prompt, in every mode

The default chat prompt gets a rule to stay appropriate for a young audience (PAPER-148). As for any change of a default prompt,
the hash of the previous default goes to `replaced_defaults.py`, so a prompt the user edited is never overwritten.

### The kill switch, in platform mode

Each message of a visitor or a student is judged before the character answers, by the **OpenAI moderation endpoint**
(`/v1/moderations`: free, multilingual), behind a port of `application`. Only the user's message is judged, not the character's
reply (the reply is streamed, so judging it afterwards would come too late; the prompt rule protects replies).

Only a **seriously harmful** message **blocks the conversation**: self-harm or suicide, sexual content involving minors, threats of
violence, and threatening hate or harassment against someone. Other flags (swear words, adult sexual content, violent scenes of the
book discussed) do not block; the prompt rule handles them. A blocking message:

- gets no answer from the character; the user sees a calm message with where to find help (in France: 3114 for suicide prevention,
  119 for children in danger; the numbers are in the translation files);
- closes the conversation: it cannot go on, and **a new conversation can be started**;
- stores an **alert** with the message, the reason and the conversation: the admin sees all alerts on an admin page; for a student,
  the teacher sees it **in red at the top of the dashboard** (phase 2). The admin and the teacher each mark it as handled, for
  themselves: it is then no longer red, and stays readable (PAPER-163);
- sends a short **e-mail without the message text** to the admin, and to the teacher for an alert in their class (once e-mails exist,
  PAPER-151).

The moderation needs an OpenAI key. In platform mode, **without an OpenAI key for moderation, the chat of visitors and students is
off** (calm message) and the admin sees a warning. A judgement that fails (provider down, timeout) lets the message through and logs
the failure without the text: the prompt rule still applies.

## 8. Teacher dashboard (phase 2)

Per class: the students, then for each student their conversations by character, with the full text (PAPER-155).

- **Who is online:** each student has a dot "online" when they wrote in the last 5 minutes, and the time of their last message. The
  page updates when it is reloaded.
- **Summarize** on a conversation: an AI summary ("talked about...") made **only on that click**, then kept; asking again after new
  messages makes a new one. Its cost counts in the class budget.
- Kill switch alerts in red at the top.
- Delete a conversation, or all of a student's.
- The page of a class holds its code and its students; its name, books, code, closing and deletion are on a settings page (PAPER-161).
- **Try a book** from a class (PAPER-166): the teacher opens any book offered to classes, and chats with the model, the moderation and
  the budget of that class. Nothing is kept, and a blocked message leaves no alert. A book offered to classes only is never tried with
  the budget of the public.
- The spending of the class this month, and whether its chat is off.

### The dashboard of the admin (PAPER-165)

The admin lands on `/admin`: new alerts and waiting requests, what is left to do to open the site, the spending of the day and of the
month, and a link to every page of the admin. The public offer is at `/admin/offer`. The conversations are listed 50 at a time, and the
spending page covers the last 30 days (PAPER-167).

## 9. E-mails, privacy page and legal notice

### E-mails (phase 2)

Sent through an e-mail port and an SMTP adapter (Brevo by default, any SMTP server works), with the SMTP settings in environment
variables never committed (PAPER-151). They leave from an address of the **new domain of the site**, whose DNS gets SPF, DKIM and
DMARC records. Texts in French and English, from translation files, in the language of the person. No e-mail holds book text or a
chat message.

| E-mail | To | Link |
|---|---|---|
| Invitation | a teacher whose request was approved | to set a password; single use, valid 7 days; the admin can send a new one |
| Password reset | a teacher who asked, or whom the admin sent it to | single use, valid 1 hour |
| New teacher request | the admin | to the admin page of requests |
| Kill switch alert | the admin; the teacher for their class | to the alert, without the message text |

The page "forgotten password" always answers the same thing, whether the e-mail exists or not. A refused teacher gets no e-mail:
the request is deleted. Any e-mail address can ask for a teacher account; the admin decides by hand. Students and visitors never get
an e-mail. Tests never send a real e-mail.

### Privacy page

A public page, in French and English, linked in the footer of every page in platform mode (PAPER-150). It says, simply:

- who runs the site and how to reach them (an address for privacy requests, set in the configuration, not in the repository);
- what is kept, for whom, and how long (section 5): public conversations with no time limit, students and their conversations 1
  year after the last message, IP hashes 30 days, backups 30 days; that **the admin can read every conversation** and a teacher
  those of their classes;
- that messages are sent to an AI provider to get the answer (which one, set by the admin), and to OpenAI's moderation;
- the kill switch and what it does;
- the cookies (session, visitor id, language), all needed for the site to work, and Turnstile against bots: no tracking, no
  advertising;
- how to ask for access or deletion (a teacher for their students, a visitor with the date of their conversation);
- that students are often minors, that their name is only a first name and an initial, that no e-mail is asked of them, and that
  the teacher informs them: creating a class needs the teacher to tick "I informed my students" (PAPER-153).

### Legal notice

A separate public page (*mentions légales*, required for a French public site), in French and English, linked in the footer next to
the privacy page: the publisher and the host, read from the configuration, never from the repository (PAPER-150).

## 10. Production (end of phase 1)

On the owner's VPS (PAPER-150): Docker Compose behind the existing Caddy (Docker network `edge`, HTTPS by Caddy), a new domain name,
the current address kept.

- The application reaches SQL Server through an internal Docker network only. The SQL Server port that is open to the Internet
  today is **closed** (checked from outside), with a strong password and an encrypted connection.
- The SQL Server driver is **`mssql-python`** (Microsoft's maintained driver) instead of pymssql, whose Linux wheels bundle an old
  OpenSSL; its license is documented.
- GitHub Actions deploys each release automatically, with the secrets in GitHub only.
- Nightly backups of the database and the data volume, kept 30 days, encrypted before they leave the VPS and copied to online
  object storage; a restore is tested once.

## 11. Phases and tickets

| Ticket | Phase | What it does |
|---|---|---|
| PAPER-142 (1/15) | 1 | This specification, decision 0014, AGENTS.md |
| PAPER-143 (2/15) | 1 | The database: SQLAlchemy, Alembic, SQLite in personal mode, SQL Server online |
| PAPER-144 (3/15) | 1 | The mode setting, the admin created by a command, sign-in with a second factor, sign-out, admin-only pages |
| PAPER-145 (4/15) | 1 | The home page with 3 featured characters; visitors chat; the model for the public and for classes; the books offered |
| PAPER-146 (5/15) | 1 | Stored conversations that can be continued, the admin page to read them |
| PAPER-147 (6/15) | 1 | Cost of each message, prices, the budgets, rate limit and Turnstile, the spending page |
| PAPER-148 (7/15) | 1 | The safety rule in the prompt and the kill switch (OpenAI moderation) with its alerts |
| PAPER-149 (8/15) | 1 | French and English, the visible language switch |
| PAPER-150 (9/15) | 1 | Production on the VPS, SQL Server closed, automatic deployment, backups, privacy page, legal notice. **End of phase 1** |
| PAPER-151 (10/15) | 2 | Sending e-mails: invitation, password reset, new requests, alerts |
| PAPER-152 (11/15) | 2 | Teacher accounts: request form, approval, invitation, admin page of teachers |
| PAPER-153 (12/15) | 2 | Classes: up to 10 per teacher, books, class code, closing, budgets per class and for all classes |
| PAPER-154 (13/15) | 2 | Students: the Class tab, 4-digit codes, students created in advance, past conversations, 1-year deletion |
| PAPER-155 (14/15) | 2 | Teacher dashboard: who is online, conversations, summary on a click, alerts in red, deleting |
| PAPER-156 (15/15) | 2 | Browser tests of the platform and documentation. No version 1.0.0, no tag, no release date |

## 12. Decisions of the owner (18 December 2026)

The nine points this document first left "to confirm", and the open questions Q9 to Q17 sent to the owner, are decided:

1. **Students joining:** the Class tab; a new name creates the student and shows a code; a known name asks for the code. The
   4-digit code is kept (section 4).
2. **No switch to stop new students from joining**; closing the class and the 40-student limit protect it (section 4).
3. **A student and their conversations are deleted 1 year after their last message** (section 5).
4. **The visitor budget is 0.05 USD a day**, days start at midnight Europe/Paris (section 6).
5. **IP hashes and backups are kept 30 days** (section 5).
6. **After a kill switch block, a new conversation can be started** (section 7).
7. **An e-mail goes to the admin for each new teacher request; none to a refused teacher** (section 9).
8. **The admin has no teacher role** on the same account (section 3).
9. **Students can reread and continue their past conversations**; their session ends when the browser is closed (section 4).

Also decided: one admin with a second factor and 12-hour sessions; the home page with 3 featured characters; public accounts after
1.0.0; analyses shown in French through a kept translation (Q9); SQL Server closed to the Internet (Q10) and the `mssql-python`
driver (Q11); a rate limit and Turnstile against bots (Q12); first name and initial only, the "I informed my students" checkbox and
the privacy page for minors (Q13); OpenAI moderation, very serious cases only, user messages only (Q14); public-domain books only
(Q15); e-mails from the new domain with SPF, DKIM and DMARC (Q16); the Groq double count fixed in PAPER-147 (Q17); prices from the
provider's list; a 20 USD monthly cap for all classes; 10 classes per teacher; a legal notice page; e-mail alerts without the message
text; "online" on the dashboard.

## 13. What is not done yet

These points of this specification are decided and not in the code:

- **PAPER-150, production:** no VPS deployment, no Caddy, no closed SQL Server port, no automatic deploy, no nightly backups, no
  legal notice page. The privacy page states what the application keeps; it does not name who runs the site, because that address
  is not in the configuration.
- **Version 1.0.0:** the owner decided to keep the current version number, with no tag and no release date.
- **Personality profiles in French (section 2.2):** the summary of a book and the short descriptions of its characters have a French
  text (PAPER-164); the long personality profile, which the chat uses, is still shown in English.
- **SQL Server driver:** the online site still uses `pymssql`, not `mssql-python`.
- **Public visitor accounts:** after this epic, a visitor account that finds past conversations. No invitation is shown.
- **Database of personal mode:** a SQLite file is created when the application starts, including in personal mode, because the
  migrations run at each start.
