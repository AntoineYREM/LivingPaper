# 0014. Two modes: personal without sign-in, platform with accounts

**Status:** accepted (epic PAPER-141, 18 December 2026). It replaces [0004](0004-no-authentication-in-v0.md) (no authentication
in version 0). It adds to [0001](0001-json-files-instead-of-a-database.md): books stay JSON files, and a relational database holds
the new data (accounts, conversations, costs).

## Context

Note 0004 kept LivingPaper for one person and asked to revisit it "before any hosted offer". That moment has come: the owner wants
LivingPaper used by real people on the owner's own site, first by anyone who wants to try the examples, then by teachers and their students.
That needs what 0004 left out: accounts, roles, budgets so that strangers cannot spend the owner's money, stored conversations so
that teachers can follow their students, and rules of safety and privacy for young users.

At the same time, someone who runs LivingPaper alone at home must keep the simple application of today: no sign-in, no teachers, no
database server to install.

## Decision

- **Two modes**, chosen by one setting:
  - **personal** (the default): exactly the application of today. One person, no sign-in, nothing stored about conversations.
    0004's rules still hold in this mode, and the README still warns that it must not be exposed to the Internet.
  - **platform** (the owner's online site): accounts and roles (admin, teacher, student; visitors without an account), budgets,
    stored conversations, a kill switch, e-mails.
- **Accounts are allowed in platform mode.** The first admin is created by a command on the server, never by a web page. Teachers
  ask for an account through a public form and the admin approves it. Students have no e-mail and no password: a name in their
  class, the class code and a personal 4-digit code.
- **A relational database** for the new data, through **SQLAlchemy** with migrations by **Alembic**, behind ports of `application`.
  The same code runs on a **SQLite** file in `data/` (personal mode, and tests) and on **SQL Server** (the owner's server, a new
  database for LivingPaper). Books, examples, prompts and settings stay files as today.
- The rules of the platform (who sees what, what is kept and how long, the budgets, the kill switch, the e-mails, the privacy page)
  are written in [the platform specification](../specs/platform.md).

## Consequences

- Personal mode must not change: every test of today keeps passing, and `docker compose up` stays enough, with no external service.
- The attack surface grows in platform mode: passwords (hashed with Argon2), sessions, rate limits on every code and password, the
  e-mail links, personal data of minors. Each ticket of the epic carries its part, and `SECURITY.md` must say which mode is meant.
- The owner pays every model call of the platform; budgets are a safety, not an option.
- The data of students and visitors fall under the GDPR: a privacy page, time limits for keeping data, and a way to ask for deletion
  are part of the work, not an afterthought.
- A paid version and a spoiler-free mode stay out of this decision.
