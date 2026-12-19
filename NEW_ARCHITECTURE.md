<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-07-29
-->

# NEW_ARCHITECTURE.md - the UQAC form engine

Shared architecture document for the two repositories that make up the UQAC form engine:
**ResearchTools** (`LARi-UQAC/ResearchTools`) and **ThesisTracker** (`JdUmuhoza/ThesisTracker`).
The same file is meant to be committed to `main` in both, so either checkout tells the whole
story — except for a known divergence between the two checkouts' copies as of 2026-10-02;
reconciling them is the operator's job.

**Status: in progress. 13 of 23 units delivered.** Twenty-three branches carry one plan document
each, and issues track them. Written 2026-07-29.

Delivered: TT-0, TT-1, TT-2, TT-8, TT-9 and TT-12 are merged to `main` in ThesisTracker, along
with the ingest-contract fix that RT-1 and RT-2 found. RT-1 through RT-6 are all merged to
`main` here (RT-5 merged 2026-09-25, PR #22; RT-6 merged 2026-09-25, PR #24), and so is RT-8
(`POST /cv/build`, merged 2026-10-09, PR #47). RT-5's `/pdf/fill`
multipart-vs-raw-body request shape was checked against the ThesisTracker side 2026-09-25: TT-3
is not built yet, so there is no existing client contract to conflict with, and no objection was
raised to what shipped.
Reconfirm once TT-3 is actually implemented. TT-7
(email one-time codes) is built but **excluded by design** until UQAC provides a mail relay:
merging it would replace the only working sign-in with a code nothing can deliver. It also
carries the `direction` role, so it gates TT-10.

**Skill renamed, 2026-09-25.** ResearchTools' `uqac-forms` skill is now `form-service`: the
form-filling mechanics were already institution-agnostic (the caller supplies the URL and field
values), only the name overclaimed UQAC-specificity. Branches RT-1 through RT-5 renamed to match
(`feat/form-service-registry`, `-field-map`, `-filler`, `-signer`, and `feat/form-service` for
RT-5). The command is now `/fetchform`. This document's own project name ("the UQAC form engine")
is unchanged: the first deployment is UQAC-specific by design (Décanat, SRF, `uqac.ca`, Quebec
Law 25), even though the underlying skill is not.

This file is meant to be identical on `main` in both repositories; section 14 tracks the
re-sync of the divergence noted at the top.

**Revision note, 2026-10-01 to 2026-10-08.** Student data and their consent. Seven operator
decisions, recorded in section 1 and detailed in sections 6, 6a, 11 and 13:

1. **Student and HQP records live only in the ThesisTracker database.** No `hqp.yaml`, no vault
   copy, no YAML override file on the ResearchTools side.
2. **Consent is one question with two checkboxes**, in the student's personal-information page:
   publication on the laboratory website, and naming in the supervisor's grant CVs (section 6a).
3. **The CCV XML export is frozen.** It is read once, to migrate the researcher's own sections to
   the laboratory website, which is the source of the researcher's data from then on.
4. **A graduate's current position and employer live in ThesisTracker** and appear only in a CV,
   never on the web.
5. **The NAS and the date of birth are stored in ThesisTracker** (2026-10-07), the NAS encrypted
   and masked (section 6). UQAC's PDF forms ask for the NAS every session; the alternative in
   practice was a copy in OneDrive and one in every email carrying a filled form. Subject to the
   privacy impact assessment of A-2.1 art. 63.5 and to the privacy officer (section 14).
6. **CV consent is required for every student row, whatever its dates** (2026-10-08, replacing the
   6-year exemption of 2026-10-02). The funder's window only splits recent from archive.
7. **The laboratory website is operated by UQAC** (operator, 2026-10-08), so publishing on it is a
   use by the same public body and the A-2.1 framing of section 6a applies to it.

Outcome when all twenty-three units land: a professor admits a student and their whole timeline appears,
from the first administrative form to the final thesis deposit; a superuser registers an official
UQAC PDF and defines its rules; the student signs in with a one-time code sent to their
institutional address and fills the form, pre-filled from what they entered last time; they sign it,
the professor corrects it and sends it back for the student's approval, the Direction countersigns
or returns it, and the completed form is emailed to the office that owns it. ResearchTools audits
the student's papers, reports and thesis and returns a correction plan the student works through
inside ThesisTracker. All of it on institutional Docker infrastructure, with automatic detection
when UQAC silently replaces a form at the same URL.

**Revision note, 2026-07-29.** Four decisions changed after the first fourteen plans were written,
and this document is the authority on all four. Every affected plan carries a scope-change block.

1. **Sign-in is an email one-time code**, not GitHub OAuth (unit TT-7).
2. **The form catalogue, the workflow rules, the field maps and the student data live in the
   ThesisTracker database**, not in a ResearchTools registry: ResearchTools is skills, agents and
   commands for a thesis, a paper, a review or a report, it cannot track a form and it cannot know
   what fills one. Its service is reduced to stateless PDF mechanics (sections 3 and 4, units TT-8
   and TT-9).
3. **A form can go backwards.** The professor sends it back to the student for a final approval, and
   the Direction sends it back to the professor when something is wrong. This is not a convenience:
   a `modify` after a `sign` means the earlier signature no longer covers the final content, so the
   engine **forces** a return rather than offering it (section 5.1, unit TT-10).
4. **A completed form is submitted by email to the office that owns it**, and each form definition
   carries its own destination address (sections 5.2 and 11, units TT-8 and TT-10).

Two units are new with this revision: **TT-11**, the student timeline created on admission
(section 7), and **TT-12**, the intake of ResearchTools correction plans (section 8).

**Revision note, 2026-09-25.** The fixed role model (`users.role`, `form_step_defs.actor_role`)
is replaced by a generic, hierarchical `services` model (section 1 row "Role/actor model",
section 5.1, section 11). Confirmed against UQAC's own live form pages before writing this down,
not assumed: SRF (finance), the Décanat's thesis-lifecycle catalogue, PSDRC (internal research
grants) and SRH (HR) each route differently, and a form is not always a PDF — PSDRC alone uses
static PDFs, JotForm-hosted web forms, and pure email routing with no form object at all,
depending on the track. `form_definitions` gains a `form_type` column (`pdf | web_form |
email_only`) for this. The professor confirmed the design in a figure comparison; two facts
drove the shape: a professor supervises more than one student (so "professor" cannot be a single
shared value), and a self-requesting professor (paying their own expense, filing their own grant)
skips the supervisor tier entirely rather than routing through a student who does not exist for
that request. **The hierarchy link itself — which office a service reports to — is edited through
ThesisTracker's own visual interface**, not a config file or a migration: this is a live,
per-relationship assignment a superuser or the Direction maintains as professors, students and
offices change, the same way form rules are already edited in the UI (section 5.4). This touches
the already-merged TT-1, TT-8 and TT-9 schemas directly, not just new units.

---

## 1. Why this shape

`README.md` TODO item 3 in ResearchTools targeted, for end of 2026, a Thesis-Tracker with user
login, a database, paperwork and forms, submission tracking, and mindmaps, with an open question
about n8n. The original proposal was Plane plus n8n plus Graphify plus a local LLM, replacing
ThesisTracker. Investigation rejected that shape.

| Question | Decision | Why |
|---|---|---|
| Plane as system of record | **Rejected** | ThesisTracker already has tested per-row RBAC that Plane Community cannot express. Migrating would trade it for one project per student and discard the nine-status domain semantics. Plane granular access control is Enterprise-only, and Plane webhooks do not cover Pages, which kills the "Pages edit triggers the mindmap" design. |
| Graphify for mindmaps | **Rejected** | Code-first knowledge-graph tool, not a research-notes concept extractor. The need is already served by the markmap view, the Obsidian vault, and `extract-futureworks` mine mode. |
| n8n now | **Deferred to Phase 3** | Every automation currently wanted is one cron and one script. Entry criteria in section 14. |
| Where the form catalogue, the rules, the field maps and the student data live | **The ThesisTracker database, edited in the UI** | Only ThesisTracker writes that database. ResearchTools is skills, agents and commands operating on a thesis, a paper, a review or a report: it cannot track a form and cannot know the information that fills one. |
| What the ResearchTools form service does | **Stateless PDF mechanics only** | Enumerate the widgets of a PDF it is handed, write given values into given fields, sign a named signature field, validate a signature. No registry, no map, no profile, no state between requests. Python holds this because `pypdf` and `pyhanko` have no Node equivalent. |
| Who may add a form or change its rules | **`owner` (superuser) or `direction`** | Every PDF comes from the University administration, so a professor neither adds forms nor rewrites the rules of an official document. A professor uses them. |
| The Direction de programme | **A `direction`-typed service, not a fourth fixed role** | Signature only: the Direction never writes a field. They see a signing queue and the rules editor, never a student's tracker. |
| Role/actor model (`users.role`, `form_step_defs.actor_role`) | **Replaced by a generic, hierarchical `services` model** (2026-09-25) | The real UQAC catalogue has offices beyond direction/dean (finance, the research décanat, HR), a professor supervises more than one student, and a self-requesting professor skips the supervisor tier entirely. A fixed enum cannot express any of that: it collapses every student's supervisor into one shared value with no email and no office of its own. See section 1a. |
| Form submission mechanism | **`form_definitions.form_type`: `pdf \| web_form \| email_only`** | Checked directly against SRF, the Décanat, PSDRC and SRH before assuming otherwise: PSDRC alone uses all three inside one page (JotForm-hosted "volets", a pure email-routing volet with no form object, and static PDFs) plus two unavailable tracks. RT-1..5's PDF pipeline (`pdf`) stays the default and best-supported case; `web_form` is a validated link-out with no fill/sign; `email_only` is a routing address (or several, keyed by sub-category) with no form object at all. |
| Where student and HQP records live (cycle, status, co-director, professional title, current position) | **The ThesisTracker database only** (2026-10-01) | One system of record. A second copy in a YAML file, the Obsidian vault or a ResearchTools folder drifts, and personal data in or beside a public repository is a Law 25 exposure. ResearchTools receives rows in a request and keeps nothing. |
| Consent to reuse student data | **One question, two checkboxes, one per purpose: web publication and grant CV** (2026-10-01) | Quebec Act A-2.1 art. 53.1 requires consent asked for each purpose, and art. 63.7 requires the most private setting by default. One box for both purposes risks being void. Section 6a. |
| The researcher's own CV data | **The CCV XML is frozen; the laboratory website is the source from then on** (2026-10-01) | The CCV is retired. `wp-portfolio-sync` reads the XML once and migrates the researcher's own sections. Its supervision section is never read. |
| A graduate's current position | **Stored in ThesisTracker, shown only in a CV, never on the web** (2026-10-01) | The CV needs it; the public page does not. A graduate keeps access through the institutional address, which is suspended only after one year of inactivity and can be reactivated, plus the personal `recovery_email` (2026-10-02). |
| Fields repeated on every form (name, address, program) | **Filled automatically from a profile store, written back on every edit** | A student types their address once. When a student or a professor corrects a value while filling, the correction is saved and becomes the default for the next form. |
| A form that needs correcting after it was signed | **Sent back, and the engine forces it** | A `modify` after a `sign` leaves the earlier signature valid over its own revision but no longer covering the final content. So the professor's correction routes the form back to the student for approval automatically, and the Direction can return it to the professor. Forward-only would produce documents whose signatures no longer mean what they appear to mean. |
| Getting the finished form to the office | **Emailed to a destination stored on the form definition** | Each official form belongs to a different office. The address is part of the definition, editable by an `owner` or the `direction`, and never supplied by the client at submission time. |
| What happens when a student is admitted | **The whole timeline is created from a template** | Forms, reports, seminar, papers per contribution, and the thesis milestones from initial to final deposit. The subject-calendar form then shifts the dates, because its values are already in the database. A student should not have to discover what is expected of them one deadline at a time. |
| Who validates a paper, a report or a thesis | **ResearchTools, which returns a correction plan** | Its auditors already produce exactly that: `paper-auditor`, `thesis-auditor`, `scopus-auditor`, `submit-checker`, `scholar-evaluation`. ThesisTracker ingests the plan and tracks the findings as a worklist; it does not re-implement the audit. |
| GitHub OAuth for sign-in | **Replaced by an email one-time code (TT-7)** | It required every user to hold a GitHub account, a handle is not an identity a supervisor recognizes, and the OAuth callback was the one step of the Vercel retirement that could not be rolled back instantly. The institutional email address becomes the username; `users.login` stays the primary key, so no data row moves. |
| Personal email (gmail, hotmail) | **Recovery and security notices only, never a login** | Rebinding an institutional address is an `owner` action, so a compromised personal mailbox alone cannot take over an account. |
| Which domains may sign in | **A configurable allowlist with no default** | `ALLOWED_EMAIL_DOMAINS`, and the application refuses to start when it is empty. A wrong default would silently admit a domain nobody vetted. |
| Runtime | **Docker only. Vercel is a development/testing harness, never a production target** | Vercel sat at 12 of 12 Hobby functions, is licensed for personal non-commercial use, and would place matricules and signed expense claims on United States infrastructure under Quebec Law 25. Confirmed by the professor, 2026-09-25: Vercel never carries real student data, so removing it is dropping a test harness, not migrating live traffic. |
| PDF library | **`pypdf`, BSD-3** | PyMuPDF is AGPL-3.0 and stays isolated in the `extract-statistic` skill. The deployable container carries no AGPL. |
| Signature | **PAdES, pluggable signer, self-signed development default** | Unblocks implementation while the Décanat and SRF acceptance question stays open. |
| Docker host | **Undecided by choice** | Compose and Caddy read the hostname from the environment. Chosen before real data loads, not before build. |

### 1a. The services model, and why the enum could not survive contact with the real catalogue

Fetched directly from UQAC's own pages before writing this down, not assumed:

- **SRF** (finance): 16 forms, all static PDF/Excel. No web forms, no visible per-form routing
  metadata on the catalogue page itself.
- **Décanat** (thesis/mémoire lifecycle): all PDF/DOCX. Real routing today is collect every
  required signature offline, then email the whole packet once to a single mailbox — not
  step-by-step online signing. Digitizing that is what TT-10 is for; it does not mean the manual
  process was wrong to model.
- **PSDRC** (internal research grants): seven "volets", each its own program. Three use
  JotForm-hosted web forms; one has no form object at all and routes by email, split across two
  different mailboxes depending on request type; two are simply unavailable.
- **SRH** (HR): no catalogue reachable from the page checked; forms likely sit behind an
  authenticated portal, unexplored.

Two consequences follow directly, neither expressible by `users.role` or `form_step_defs.actor_role`:

1. **A professor supervises more than one student.** "Professor" cannot be a single shared value:
   Prof. X supervising Student A and Student B is the same person holding two separate
   relationships, each potentially routing to a different office depending on the form's own
   category (a thesis form goes to the Décanat; an expense claim goes to SRF).
2. **A self-requesting professor skips a tier.** When the professor is paying their own expense or
   filing their own grant, the chain has no student in it at all — the supervisor tier does not
   apply and must not be forced into the model as an empty or fabricated row.

The `services` table (section 11) replaces the enum with one row per relationship: a
`service_type` (a data value from a configurable catalogue — `student`, `supervisor`,
`direction`, `dean_office`, `finance`, `research_office`, and so on — never a schema enum), a
`parent_service_id` expressing which office or person it reports to, an `assigned_login` (which
can repeat: the same person holds many service rows), and its own `email`, independent of any
other service's. A form step names only the `service_type` it needs; the concrete row is found by
walking the requester's own chain of `parent_service_id` links up to the nearest match, stopping
early — never inventing an intermediate row — when a tier such as `supervisor` does not apply.

**The hierarchy link is edited in the UI, not migrated or hardcoded.** Which office a supervisor's
service reports to, which student a supervisor's service belongs to, and that service's own
email are all live, per-relationship data a superuser or the Direction maintains as people and
assignments change — the same editing surface TT-8 already gives form rules (section 5.4), not a
one-time seed.

---

## 2. System context

```mermaid
flowchart TB
  subgraph People["People"]
    STU["Student<br/>fills, signs"]
    PROF["Professor<br/>corrects, signs"]
    DIRE["Direction<br/>countersigns, owns the rules"]
    SUPER["Superuser<br/>registers forms, owns the rules"]
  end

  subgraph TT["ThesisTracker - system of record"]
    APP["React SPA + API<br/>papers, journal, ideas, meetings,<br/>mindmap, forms"]
    CAT["Form catalogue<br/>definitions, rules, field maps,<br/>submission address"]
    PROF_STORE["Profile store<br/>shared field values, write-back"]
    TIME["Student timeline<br/>forms, reports, seminar,<br/>papers, thesis"]
    PLANS["Correction plans<br/>findings as a worklist"]
    DB[("Postgres<br/>row-level ownership")]
  end

  subgraph RT["ResearchTools"]
    SVC["PDF service<br/>widgets, fill, sign, validate<br/>stateless"]
    AUD["Auditors in Claude Code<br/>paper, thesis, review,<br/>submitcheck, ScholarEval"]
    SCOPUS["scopus skill<br/>metadata and validation"]
  end

  subgraph Outside["Outside"]
    UQAC[("www.uqac.ca<br/>official PDF forms")]
    ELS[("Elsevier Scopus API")]
    MAIL[("Institutional SMTP relay")]
    OFFICE[("Decanat and SRF<br/>submission mailboxes")]
  end

  STU --> APP
  PROF --> APP
  DIRE --> APP
  SUPER --> APP
  APP <--> DB
  CAT --- DB
  PROF_STORE --- DB
  TIME --- DB
  PLANS --- DB
  APP -->|"download, fingerprint,<br/>drift check"| UQAC
  APP -->|"shared secret, private network<br/>PDF bytes plus values"| SVC
  APP -->|"one-time sign-in code"| MAIL
  APP -->|"the completed signed form"| MAIL
  MAIL --> OFFICE
  APP -->|"publications, via the service"| SVC
  SVC --> SCOPUS
  SCOPUS -->|"validated metadata, DOI"| ELS
  PROF -->|"runs an audit"| AUD
  AUD --> SCOPUS
  AUD -.->|"the correction plan,<br/>uploaded as an artifact"| PLANS
  PLANS -.->|"findings to work through"| STU

  classDef tt fill:#DBEAFE,stroke:#1E40AF,color:#14181F
  classDef rt fill:#D1FAE5,stroke:#065F46,color:#14181F
  classDef out fill:#F3F4F6,stroke:#6B7280,color:#14181F
  class APP,DB,CAT,PROF_STORE,TIME,PLANS tt
  class SVC,AUD,SCOPUS rt
  class UQAC,ELS,MAIL,OFFICE out
```

**Dependency direction is one way: ThesisTracker depends on ResearchTools, never the reverse.**
ThesisTracker never calls Elsevier and never holds the Scopus key. The key, the throttling, and the
approved-publisher policy stay in ResearchTools. Note what moved with the revision: ThesisTracker
now downloads and fingerprints the UQAC PDFs itself, because it owns the catalogue, and a download
plus a SHA-256 is a `fetch` in Node.

---

## 3. The two repositories

| | ResearchTools | ThesisTracker |
|---|---|---|
| Role | Stateless PDF mechanics, plus the academic toolbox that audits the work | System of record: catalogue, rules, data, timeline, interface |
| Stack | Python 3.13, FastAPI, `pypdf`, `pyhanko`, plus the Claude Code agents | Node 20 ESM, React 19, Vite 8, Postgres |
| Visibility | Public | Private |
| Knows about | What a PDF widget is, how to write a value into one, how to sign, and how to judge a paper or a thesis against the literature | Which forms exist, who fills what, in what order, with which data, and what is expected of each student by when |
| Does **not** know | Which forms exist, who a student is, what any field means, how anyone signs in, what a deadline is | How to parse a PDF, how to validate a reference |
| State it keeps | None per request. A signing certificate, nothing else | Everything: catalogue, rules, maps, profiles, documents, workflow position, timeline, findings |
| New surface | `.claude/skills/form-service/` (PDF mechanics), `deploy/form-service/` | `api/_lib/routes/`, `server/`, the catalogue, the profile store, the workflow engine, the timeline, correction-plan intake, email-code sign-in |
| Direction of travel | Produces artifacts: filled bytes, signed bytes, an improvement plan | Consumes them, tracks them, and shows them to a person |

The boundary rule, corrected: **ResearchTools manipulates PDF bytes, ThesisTracker knows what they
mean.** A form code, a profile key, a role, an email address, and an ownership guard never appear in
ResearchTools code. A `pypdf` call never appears in ThesisTracker code.

The consequence worth stating plainly: **the ResearchTools service is a function, not a system.**
Hand it a PDF and a set of field values and it hands back a PDF. It cannot answer "which forms
exist", "who signs this next", or "what is this student's address", because it holds nothing. That
is what makes it safe to deploy publicly-sourced code beside private student data: it has no data.

Identity is entirely ThesisTracker's. The service authenticates a **machine** with a shared secret
and never sees a user, a session, or an email address.

**RT-7's corpus index is academic tooling, not the form-service function above.** Its parse cache
(`<citekey>.parsed.md` / `.parsed.meta.json`, gitignored, next to each cached source) and its
opt-in pgvector store belong to `.claude/skills/extract-statistic/`, the academic toolbox row of
the table above, not `.claude/skills/form-service/`. The pgvector store does ride the same `db`
service RT-5 already added to `deploy/docker-compose.yml`, so no separate vector vendor or
Postgres instance is introduced - but the form-service function itself stays exactly as stateless
as the table states.

**The CCV XML is read once, by `wp-portfolio-sync` (RT-9).** It migrates the researcher's own
sections (funding, implications, services, distinctions) to the laboratory WordPress site, and from
then on the website is the source of truth for the researcher's data. The parser drops the
supervision section entirely: student data are never read from the XML, because they live in
ThesisTracker and need the student's consent.

### 3.x CV build boundary

`POST /cv/build` (RT-8) follows the same shape as `/pdf/fill`: ThesisTracker calls, ResearchTools
renders and keeps nothing. Request: `model` (a `cv_model.json` document with inline `prose`, no
`prose_file`), `hqp` (the consenting students' rows: `name`, `cycle`, `start`, `end`, `consent_cv`,
and optionally `current_position` / `current_employer`), `reference_year` (the year the recent/
archive window ends), and `target` (`latex` | `text` | `both`, default `both`). Response:
`{"latex": str | null, "text": str | null, "hqp": {"recent": int, "archive": int}}`. No LaTeX is
compiled on the service (C2): the PDF and the page-budget check stay local to the
`narrative-cv` skill. **Consent is mandatory for every row, whatever its date** (C6 revised,
operator 2026-10-08): the window is per-funder (6 years NSERC/tri-agency, 5 FRQ) and decides only
which heading a row prints under, never whether consent is required - distinct from UQAC's
unrelated 7-year data-retention period, which stays outside this endpoint. `consent_cv` is
checked by full date against `reference_year` and must not predate the row's own `start` (owner
decision Q1, 2026-10-08). Section 2 of the model is capped at 10 items (Q2), and an unknown key
anywhere in the model - top level, an item, or a digit-shaped stray section key - is refused with
the key named, since a key is the model's own fixed vocabulary rather than student data; a
non-digit section key is the one exception, refused without being named, since it can itself
carry caller-controlled free text (Q3). A section value that is not an object is refused the
same way, whether truthy (an int, a string) or falsy (`0`, `false`, `""`, `[]`, `{}`) - only an
absent key or an explicit `null` reads as "no section" (owner decision, Low-3, 2026-10-09). A
model's own section 1/3 prose is trusted, raw LaTeX by
design (M4): until TT-13 only the researcher authoring the `cv_model.json` can write it, so no
control strips or sandboxes it here - an accepted risk, reconsidered the day TT-13 lets someone
else supply the model.

---

## 4. Runtime topology

One compose file, one network, one public door.

```mermaid
flowchart TB
  NET["Internet"] -->|":80, :443"| CADDY["caddy<br/>hostname from APP_HOST"]

  subgraph COMPOSE["Docker Compose network"]
    CADDY --> APP["app<br/>ThesisTracker<br/>Express + built SPA<br/>:3000"]
    APP --> DB[("db<br/>Postgres 17<br/>catalogue, rules, maps,<br/>profiles, documents")]
    APP -->|"X-Form-Service-Key<br/>PDF bytes plus values"| FS["form-service<br/>ResearchTools FastAPI<br/>:8080 - stateless"]
    FS --> CERT[("certs volume<br/>signing material only")]
  end

  APP -.->|"form download<br/>and drift check"| UQAC[("www.uqac.ca")]
  APP -.->|"one-time sign-in code"| MAIL[("SMTP relay")]
  FS -.->|"publications, cached<br/>and rate limited"| ELS[("Scopus API")]

  HOST["Host loopback<br/>127.0.0.1:3001"] -.-> APP

  classDef private fill:#FEF3C7,stroke:#B45309,color:#14181F
  classDef public fill:#DBEAFE,stroke:#1E40AF,color:#14181F
  class FS,DB,CERT private
  class CADDY public
```

Deliberate properties:

- **The form service has no published host port.** It is reachable only on the compose network, so
  the shared secret never crosses a public interface.
- **The form service keeps one volume, for signing material.** It no longer caches PDFs or stores
  field maps: those are rows in the ThesisTracker database.
- The app is published on `127.0.0.1` only; everything public goes through Caddy.
- Every hostname comes from the environment. No domain is hardcoded anywhere.
- The `pgvector` extension is needed by RT-7 only. It rides whichever Postgres the deployment
  gives it; the compose files are written so a merged or a separate instance both work.
- **Every student-data flow runs ThesisTracker to ResearchTools, never the reverse.** ThesisTracker
  selects the consenting rows and sends them in the request; the service renders and keeps
  nothing. Two flows use this shape: the grant CV (`POST /cv/build`, RT-8) and, once decided, the
  public `/etudiants/` page (Phase 2 below).
- **ThesisTracker's filter is the contract; the service's 422 is a backstop.** A student with no
  CV consent in force is not sent, and so does not appear in the CV at all: no placeholder, no
  "name withheld" line. `/cv/build` still refuses (422) a row that arrives without `consent_cv`,
  which can only happen through a ThesisTracker defect. `consent_cv` is the `granted_at` date of
  the student's in-force `grant_cv` row in `consents` (section 11).
- **A withdrawal acts on the next output, never retroactively.** The service keeps nothing, so a
  withdrawn student is absent from the next CV build; a CV already generated and submitted to a
  funder is not recalled. On the web, the student is removed at the next `/etudiants/`
  publication (Phase 2), which must run when a web consent is withdrawn rather than on a schedule.

**Phase 2, the public student page (open).** ThesisTracker would update the laboratory's
`/etudiants/` page with web-consenting students only, by calling a stateless ResearchTools
endpoint the way it calls `form-service`. That endpoint would reuse `render_phq` from
`wp-portfolio-sync`, whose record contract is fixed: required `etudiant`, `type_diplome`,
`statut`, `debut`, `fin`, `role`, `titre_projet`; optional `titre_professionnel` (used only when
the degree gives no title) and `codirecteur`. A graduate's current position is never in this
payload. Still undecided: the request payload, who holds the WordPress credential, and the consent
field names (section 14).

Vercel served as a development/testing front door while the Docker stack was being built. It is
never the production target and carries no real student data (confirmed 2026-09-25); production
runs on the Express/Docker door only. One implementation, two doors during development:
`api/_lib/routes/*.js` holds every handler, a thin Vercel entry dispatches on method plus query
parameter, and the Express app mounts the same handlers on REST paths.

```mermaid
flowchart LR
  subgraph ONE["One implementation"]
    R["api/_lib/routes/&lt;resource&gt;.js<br/>named handlers<br/>list, get, create, update,<br/>remove, fill, sign, advance"]
  end
  V["api/&lt;resource&gt;.js<br/>Vercel dispatcher<br/>method + query param"] --> R
  E["server/index.js<br/>Express adapter<br/>REST paths"] --> R
  R --> L["_lib: auth, scope, crud, entities, db,<br/>form-rules, profile-store, form-service client"]
```

---

## 5. Per-form workflow rules

**Every registered PDF carries its own rules.** They are defined once, when the PDF is added to the
catalogue, and they say who touches the form, in what order, and what each of them may do.

### 5.1 The capability model

A form definition owns an ordered list of steps. Each step names one **service type** (section 1a)
and grants a subset of five capabilities. The concrete service — which specific supervisor, which
office — is resolved per `form_instance` from its owning student's own `services` chain, never
fixed at the definition level:

| Capability | Meaning | Enforced by |
|---|---|---|
| `fill` | may write a field that is currently **empty** | the route rejects a write to a non-empty field |
| `modify` | may **overwrite** a field that already has a value, to correct an error | the route rejects any write when absent |
| `sign` | must sign the signature field named by the step | the step cannot complete without it |
| `return` | may send the form back to an earlier step, with a reason that is recorded | the route rejects a return by a step that lacks it, and a return with no reason |
| `submit` | performs the final submission by email to the destination on the definition | only a step with this capability may submit, and only when every earlier step is complete |

What each actor does, in the University's own terms:

| Step | Actor | `fill` | `modify` | `sign` | `return` | What they actually do |
|---|---|---|---|---|---|---|
| 1 | `student` | yes | **yes, own situation only** | yes | no | Sees the form already filled in. Adds or corrects anything about their own situation, then signs. |
| 2 | `professor` | yes | yes | yes | **yes, to the student** | Corrects an error, sends it back for the student's approval, then flags it forward. |
| 3 | `direction` | no | no | yes | **yes, to the professor** | Countersigns, or returns it to the professor when something is wrong. |

Two things in that table are new and both matter.

**The student may modify, not only fill.** The form arrives pre-filled from the profile store, and a
pre-filled value is not necessarily right: an address changes, a program code was entered wrongly
last year. The student corrects anything about their **own situation**, which in practice means every
field their step owns. What they cannot touch is a field belonging to the professor's step or the
Direction's.

**A form can go backwards, and sometimes it must.** This is the part that is not a preference:

> A PAdES signature covers the revision of the document that existed when it was applied. When the
> professor modifies a field at step 2 that the student signed at step 1, the student's signature
> stays cryptographically **valid over its own revision** but no longer **covers the final content**.
> A viewer reports exactly that: signed, and altered since signing.

So the engine does not leave the return to the professor's judgement. **When a step modifies a field
that an earlier step signed, the instance is routed back to that signer automatically**, and cannot
advance until they approve and re-sign. The professor's "send back to the student" is therefore the
normal path after any correction, not an exception, and the professor's own step is not complete
until the student has approved.

A `return` that follows no modification is still available and still useful: the Direction returning
a form to the professor because a date is wrong, or the professor returning it to the student because
a required attachment is missing. Every return carries a reason, and the reason is shown to the person
it lands on. A return with no reason is refused, because "sent back" with no explanation is a message
nobody can act on.

Two guards keep the loop from being abused:

- A step may only return to an **earlier** step, never forward. Forward movement is signing.
- A return is recorded in the audit trail with its reason, so a form that has bounced three times
  shows why each time.

### 5.2 Three worked examples, each ending in a submission

Every form ends the same way: **submitted by email to the office that owns it.** The destination is
`form_definitions.submission_email`, set when the form is registered.

```mermaid
flowchart LR
  subgraph A["Thesis subject registration - three signatures"]
    A1["1. student<br/>fill + modify + sign"] --> A2["2. professor<br/>fill + modify + sign<br/>return to student"]
    A2 -.->|"returned for approval"| A1
    A2 --> A3["3. direction<br/>sign, return to professor"]
    A3 -.->|"issue found"| A2
    A3 --> A4["4. professor<br/>submit by email<br/>decanat-mth@uqac.ca"]
  end
  subgraph B["Deposit authorization - professor only"]
    B1["1. professor<br/>fill + modify + sign"] --> B2["2. professor<br/>submit by email"]
  end
  subgraph C["Expense claim - two signatures"]
    C1["1. student<br/>fill + modify + sign"] --> C2["2. professor<br/>modify + sign<br/>return to student"]
    C2 -.->|"returned"| C1
    C2 --> C3["3. professor<br/>submit by email<br/>srf-depenses@uqac.ca"]
  end
```

The dotted edges are returns. In example A the professor correcting a student field sends the form
back automatically, because the student's signature no longer covers the corrected content.

A form with a single professor step never appears in a student's list at all. A form whose first step
is the student's appears for the student and only reaches the professor when the student completes
their step.

### 5.3 The submission step

The last step of every definition carries `submit`. It is deliberately **a step with an actor, not an
automatic side effect of the last signature**, for one reason: emailing a signed official document to
an administrative office is outward-facing and cannot be undone. A person presses it.

| Property | Decision |
|---|---|
| Where the address lives | `form_definitions.submission_email`, plus optional `submission_cc`. Set at registration, editable by `owner` or `direction` only. |
| Who may change it | Nobody else. **The client never supplies a destination at submission time**, so no caller can email an official signed form to an address of their choosing. |
| What is sent | The final signed PDF, and nothing else. No profile data in the body. |
| What is recorded | A `form_step_events` row with `action = 'submit'`, the destination, the message id from the relay, and the document SHA-256. |
| On failure | The instance stays `AwaitingSubmission` and the failure is shown with the relay's message. A retry is the same button. Nothing is silently marked submitted. |
| Can it be sent twice | No. Once a submission is recorded, the step is complete and the button is gone. A resend is an `owner` action that records why. |

The relay is the same institutional SMTP relay that carries the sign-in codes (section 13), so a
signed official form never transits a third-party mail vendor.

### 5.4 Who defines the rules

**`owner` (superuser) or `direction`. Never a professor, never a student.** Every PDF comes from the
University administration, so a professor neither adds a form nor rewrites the rules of an official
document; they use them.

Registration is a guided flow, because the rules cannot be guessed from the file:

```mermaid
sequenceDiagram
  autonumber
  participant U as Superuser or Direction
  participant A as ThesisTracker API
  participant F as PDF service
  participant D as Postgres

  U->>A: upload the official PDF, its source URL,<br/>and the office address it is submitted to
  A->>A: validate: %PDF magic, size cap, https source,<br/>a deliverable submission address
  A->>F: POST /pdf/widgets (the bytes)
  F-->>A: every widget: name, type, page, rect, on-states
  A->>D: store the definition, its SHA-256, the submission address,<br/>and the raw widget list
  A-->>U: "56 fields found. Map them, then define the steps."
  U->>A: bind each field to a profile key, a literal, or "not filled"
  U->>A: define the ordered steps: service type, fill, modify, sign,<br/>return target, signature field, and which step submits
  A->>A: validate: signature fields exist, service types exist in the catalogue, return target is earlier,<br/>exactly one step submits, last step submits, and each step has capability
  A->>D: store the field map and the step definitions, status active
  A-->>U: the form is available to whichever service its first step names
```

Nothing is inferred. A field nobody fills is marked as such explicitly, so a blank on an official
form is a decision on the record rather than an oversight. The submission address is asked for at
registration rather than at submission time, so nobody has to know it under pressure and no caller
can choose it.

---

## 6. Shared fields and the profile store

Many forms ask for the same things: name, permanent code, address, program, supervisor. A student
types them once.

```mermaid
flowchart LR
  P[("profile_values<br/>owner_login, key, value")] -->|"pre-fill"| F["Fill a form<br/>step 1"]
  F -->|"student corrects the address"| W["write-back"]
  W --> P
  P -->|"pre-fill, now corrected"| F2["Fill the next form"]
  F3["Professor corrects the program<br/>at step 2"] -->|"write-back"| P

  classDef store fill:#D1FAE5,stroke:#065F46,color:#14181F
  class P store
```

Rules, each enforced server-side:

- A field bound to a profile key is **pre-filled** from the store, so the student sees it already
  entered and only corrects it if it is wrong.
- **Any `fill` or `modify` writes back.** A student correcting their address, or a professor
  correcting a program code, updates the store and therefore every later form.
- The write-back is **owner-scoped**: it updates the profile of the student the form belongs to,
  never the profile of the person doing the editing. A professor correcting a student's address
  writes the student's profile, and the audit trail records who did it.
- Every change is versioned, so "the address was wrong on the form I submitted in March" is an
  answerable question.
- A field bound to a literal or marked as not filled is never written back.

**Fields that only the student provides** (decision of 2026-10-07). The student enters and
corrects them; the professor's write-back above never overwrites them.

| Field | Where it lives | Note |
|---|---|---|
| UQAC email | `users.email` | The login, never typed again |
| Personal email | `users.recovery_email` | Recovery sign-in |
| Matricule, code permanent, last name, given names, address, phone number | `profile_values` | Pre-fill every form |
| Date of birth | `profile_values` | Sensitive: never in a CV, a web page or an export |
| Social insurance number (NAS) | `profile_values`, **encrypted** | See below |

**The NAS is stored**, because UQAC's PDF forms ask for it every session, and the alternative in
practice is a copy in the student's OneDrive folder plus one in every email that carries a filled
form. One encrypted copy in ThesisTracker is the smaller exposure. It carries rules no other field
has:

- Encrypted at rest at column level, with the key held outside the database (environment, like
  `SESSION_SECRET`).
- Shown masked (last three digits) to everyone but the student. It is written into a PDF only for
  a form whose field map binds it, and only at that form's own step.
- Sent to the form service only as a fill value; the service already persists nothing and logs no
  field value (section 13).
- Never in a CV, a web page, an export, a log or an audit-trail value. The audit trail records
  that it was read or changed, never what it is.
- A signed PDF that carries it stays in `form_documents`, so the retention policy of those
  documents covers it too (section 14).

The profile store also holds the student's **career record**: cycle, period, status, project
title, co-director, professional title (such as the OIQ "ing."), and after graduation the current
position and employer. This is the only place these values live (decision of 2026-10-01).

### 6a. The consent block

**Consent is one question with two checkboxes, in the student's personal-information page**,
beside the personal email and the phone number. It is not a form of the workflow engine and has no
steps: the student ticks or unticks a box, and that is the whole act.

```
Consentement (facultatif)
[ ] Publier mon nom et mon projet sur le site web du laboratoire
[ ] Me nommer dans les CV de subvention de mon directeur
Refuser n'a aucun effet sur votre encadrement. Retrait possible en tout temps.
```

The same block in English, shown when the interface is in English. Each language is its own
`text_version`, and the `language` column of `consents` records which one the student saw.

```
Consent (optional)
[ ] Publish my name and my project on the laboratory website
[ ] Name me in my supervisor's grant CVs
Refusing has no effect on your supervision. You may withdraw at any time.
```

**The web box covers more than a name and a project.** Phase 2's `render_phq` also prints the
degree type, status, period, role, the co-director's name and a professional title. Before Phase 2
is built, either the web box's wording lists those fields (a new `text_version`) or the Phase 2
payload drops them (section 14).

Each rule below comes from the Quebec Act respecting access to documents held by public bodies
(chapter A-2.1, as amended by Law 25), read on LégisQuébec on 2026-10-01 and re-read on 2026-10-09,
consolidation "À jour au 12 août 2026". UQAC is a public body under it: art. 6 covers the
universities named in chapter E-14.1, art. 1, 9° of which names "l'Université du Québec et ses
universités constituantes". Graduate students are adults, so the minors' rule of art. 53.1, second
paragraph, does not arise.

| Rule | Source | What ThesisTracker does |
|---|---|---|
| Consent is "demandé à chacune de ces fins" | art. 53.1 | Two boxes, one per purpose. Never one box for both. |
| A written request is presented "distinctement de toute autre information" | art. 53.1 | Its own titled block on the page, not mixed with the email and phone fields, and never inside the sign-up terms |
| Consent is valid only "pour la durée nécessaire" | art. 53.1 | Each consent states its duration. The CV consent is required for every student listed, whatever the dates (decision of 2026-10-08, replacing the 6-year exemption of 2026-10-02). The funder's window (6 years NSERC/tri-agency, 5 years FRQ) only decides whether a student is listed as recent or archive. |
| A consent not given in conformity "est sans effet" | art. 53.1 | Each grant stores its date and the version of the text shown, so it can be proven |
| Privacy settings give the highest confidentiality "par défaut" | art. 63.7 | Both boxes start unticked. The article targets a service offered "au public", which a student account may not be; the default is applied as a design choice either way |
| A system project handling personal information gets a privacy impact assessment, with the access committee consulted "dès le début du projet" | art. 63.5 | Required for ThesisTracker, whose consent, profile and NAS storage are all in scope (section 14) |
| At collection, say whether it is optional and what refusing or withdrawing does | art. 65 | The note under the boxes |
| Reuse for another purpose needs consent, unless the purpose is compatible ("un lien pertinent et direct"), in which case it is logged in the art. 67.3 register | art. 65.1 | Consent is the route taken. Whether an exception applies is UQAC's privacy officer's call, not the system's. |
| Information about "l'exercice par la personne concernée d'une fonction au sein d'une entreprise, tel que son nom, son titre et sa fonction" is outside the protection rules | art. 55 al. 2 (A-2.1 itself, text read 2026-10-09) | Noted for a graduate's job title and employer only, and still gated by the CV consent box. A student's status as a student stays protected. |

Two rules that the law does not dictate but the design needs:

- **Only the student changes their own consent.** The profile write-back of section 6 lets a
  professor correct a student's address. It must never touch a consent box, or the consent would
  not be the student's.
- **Withdrawal survives graduation.** A graduate signs in with the institutional address, which is
  suspended only after one year of inactivity and can be reactivated (stated by the operator on
  2026-10-08 as documented by UQAC IT; the IT document is not yet cited here), or through the
  personal `recovery_email` (decision of 2026-10-02).
- **A graduate's position and employer are collected from the graduate**, through the same
  personal-information page, and are used only under the CV box. Nothing else collects them.

---

## 7. The student timeline

**When a professor admits a student, the whole timeline appears.** Not a blank tracker: the forms, the
reports, the seminar, one entry per planned paper, and the thesis milestones from initial to final
deposit. A doctoral candidate should not have to discover what is expected of them one deadline at a
time.

```mermaid
flowchart TB
  ADMIT["Professor approves a pending user<br/>role becomes student"] --> INST["Instantiate the timeline<br/>from the template for their cycle"]
  INST --> ITEMS

  subgraph ITEMS["timeline_items, one row each"]
    F["Administrative forms<br/>subject registration, work plan,<br/>deposit authorization"]
    R["Reports<br/>annual progress"]
    S["Seminar"]
    P["Papers, one per contribution<br/>C1..C5 from the mindmap<br/>first submission to final"]
    T["Thesis<br/>initial deposit to final deposit"]
  end

  CAL["The subject-calendar form<br/>is completed and signed"] -->|"its dates are already<br/>in the database"| SHIFT["Shift the timeline<br/>to the real dates"]
  SHIFT --> ITEMS
  PROJ["The thesis project definition<br/>on the same form"] --> SHIFT

  classDef gen fill:#DBEAFE,stroke:#1E40AF,color:#14181F
  class INST,SHIFT gen
```

### 7.1 Where the dates come from

Three sources, in increasing authority:

| Source | Gives | Authority |
|---|---|---|
| The template for the student's cycle | the shape: which items exist and their offsets from admission | lowest, a starting point |
| The **subject-calendar form**, once completed | the real dates, and the thesis project definition | **overrides the template** |
| A professor or the student editing an item | one date at a time, with a reason | highest, and recorded |

The calendar form needs no parser and no upload: **its values are already rows.** A form's field map
binds each widget to a profile key, so once the calendar form is filled, the dates are in the
database and the timeline reads them directly. That is a direct benefit of having put the form data
in ThesisTracker rather than in a ResearchTools registry.

### 7.2 What a timeline item is

One row per expected thing, whatever kind it is, so one view shows the whole degree:

| Kind | Links to | Completed when |
|---|---|---|
| `form` | a `form_definitions.code`, and its instance once created | the instance is `Submitted` |
| `report` | a document | the document is accepted |
| `seminar` | a date and a title | marked done by the professor |
| `paper` | a `papers` row, and therefore a contribution `C1` to `C5` | the paper reaches `Published` |
| `thesis` | a milestone, `initial_deposit` or `final_deposit` | the deposit is recorded |

The paper items come from the contributions the mindmap already draws, so the timeline and the
mindmap are two views of one plan rather than two plans that drift apart. A paper item tracks the
whole arc the `papers` entity already models, from first submission to final acceptance, through the
nine statuses that exist today.

### 7.3 What the timeline is not

- **It is not a scheduler.** Nothing runs because a date arrives. Deadline reminders are Phase 3
  (section 14) and need one cron, not a workflow engine.
- **It is not a gate.** A late item is late and visible; it does not block a form or a signature. The
  administration's rules gate those, not this timeline.
- **It is not fixed.** A thesis changes shape. Every item is editable by the professor, with the
  change recorded, and the template only ever seeds.

---

## 8. Validation and correction plans

**ResearchTools validates, ThesisTracker tracks.** This is the same boundary as everywhere else, applied
to academic content instead of forms.

```mermaid
sequenceDiagram
  autonumber
  participant P as Professor in Harness
  participant RT as ResearchTools auditors
  participant A as ThesisTracker API
  participant S as Student

  P->>RT: /auditpaper, /auditthesis, /auditreview,<br/>/submitcheck, scholar-evaluation
  RT->>RT: validate every reference against Scopus,<br/>audit method, results, statistics, future works,<br/>run the deliberation panel, score with ScholarEval
  RT-->>P: an improvement plan with track-change markup,<br/>plus a ScholarEval score report
  P->>A: upload the plan against the paper, report or thesis
  A->>A: split it into findings: severity, section,<br/>the quoted passage, the recommendation
  A-->>S: a worklist, one item per finding
  S->>A: mark a finding addressed, with what changed
  A-->>P: progress per finding, and what is still open
```

### 8.1 Why the audit is not a service endpoint

The auditors are not functions. `paper-auditor` reads a whole manuscript, validates every reference
against Scopus, runs a two-round cross-model deliberation panel, scores with `scholar-evaluation`, and
pauses for a human at defined checkpoints. Running that behind an HTTP request would mean
reimplementing it as something it is not.

So the artifact crosses the boundary, not the computation: **the plan is produced in Claude Code, as
today, and ingested by ThesisTracker.** ThesisTracker turns it into findings and tracks them. It never
re-implements the audit, and it never claims a score it did not receive.

> If the intent was a live endpoint that audits on demand, say so and this section changes. The
> artifact route is what the existing agents actually support, and it is why this unit is small.

### 8.2 What a finding is

| Field | Meaning |
|---|---|
| `severity` | `critical`, `major`, `minor`, from the auditor's own classification |
| `section` | where in the work, so the student can find it |
| `quote` | the passage the auditor flagged, verbatim |
| `recommendation` | what to do about it |
| `status` | `open`, `addressed`, or `rejected` with a reason |

**A finding is never silently closed.** `rejected` needs a reason, because a student disagreeing with
an auditor is a legitimate outcome that the professor should see rather than a state to hide. And a
score is stored as received: ThesisTracker displays what ResearchTools reported and does not compute
its own.

---

## 9. The drift guard

The piece that makes the engine survive contact with UQAC. Forms can be added, modified, or
withdrawn by the administration at any time, always at the same URL. **This now lives in
ThesisTracker**, which owns the catalogue: a download and a SHA-256 comparison is a `fetch` in Node.

```mermaid
stateDiagram-v2
  [*] --> Draft: superuser uploads the PDF
  Draft --> Active: field map complete and steps defined
  Active --> Stale: scheduled check finds a SHA-256 mismatch
  Stale --> Draft: superuser re-maps the changed fields
  Active --> Retired: the administration withdraws the form
  Active --> Active: check passes

  note right of Stale
    No new form instance can be created, and no
    in-flight instance can advance. The UI greys the
    entry out and names the fields that changed.
    Silent drift producing a wrong-looking official
    form is the failure mode this must not have.
  end note
```

The check re-downloads each active definition, compares the SHA-256, and on a mismatch asks the PDF
service for the new widget list, diffs it against the stored map (added, removed, relocated fields),
marks the definition `stale`, and notifies the superuser and the Direction. An in-flight instance is
frozen rather than silently continued on a form that no longer matches its map.

---

## 10. Form instance lifecycle

A form instance walks its definition's steps, forwards by signing and backwards by returning. Status
is derived from the position, not typed in by hand, which is why the previous fixed six-status flow is
gone.

```mermaid
stateDiagram-v2
  [*] --> Draft: instance created from an active definition
  Draft --> AwaitingStep: pre-filled from the profile store
  AwaitingStep --> AwaitingStep: the current actor fills or modifies
  AwaitingStep --> StepSigned: the current actor signs
  StepSigned --> AwaitingStep: a later step exists, flagged to its actor
  StepSigned --> AwaitingSubmission: every signing step is done
  AwaitingStep --> AwaitingApproval: a modification broke an earlier signature
  AwaitingApproval --> AwaitingStep: the earlier signer approved and re-signed
  AwaitingStep --> Returned: the actor returns it, with a reason
  Returned --> AwaitingStep: it lands on the earlier step's actor
  AwaitingSubmission --> Submitted: emailed to the office on the definition
  AwaitingSubmission --> AwaitingSubmission: the send failed, retry
  Submitted --> Accepted
  Submitted --> Rejected
  Rejected --> AwaitingStep: reopened at a named step by a superuser
  AwaitingStep --> Frozen: its definition went stale
  Frozen --> AwaitingStep: the definition is active again

  note right of AwaitingApproval
    NOT a choice. A modify at step 2 of a field
    signed at step 1 leaves that signature no
    longer covering the final content, so the
    engine routes it back automatically.
  end note

  note right of Returned
    A return carries a mandatory reason and may
    only go to an EARLIER step. Forward movement
    is signing.
  end note
```

Signatures accumulate: each step's signature is a PAdES incremental update appended to the previous
one, so signature 2 does not invalidate signature 1 and the final PDF carries a verifiable chain in
step order. What a later **modification** does break is the *coverage* of an earlier signature, which
is what `AwaitingApproval` exists to repair.

`AwaitingSubmission` is a real resting state, not a formality: a form can sit there because the relay
was down. It is never marked `Submitted` until a message id comes back.

---

## 11. Data model

New tables in bold. The four original entities are unchanged, and they and the form tables share one
ownership and audit layer, which is why `crud.js`, `scope.js` and `auth.js` are not modified.

```mermaid
erDiagram
  users ||--o{ papers : owns
  users ||--o{ journal_entries : owns
  users ||--o{ ideas : owns
  users ||--o{ meetings : owns
  users ||--o{ form_instances : owns
  users ||--o{ profile_values : owns
  users ||--o{ timeline_items : owns
  users ||--o{ review_artifacts : owns
  users ||--o{ consents : "grants (student only)"
  users ||--o{ services : "may hold (assigned_login)"
  services ||--o{ services : "reports to (parent_service_id)"
  form_definitions ||--o{ form_step_defs : "ordered steps"
  form_definitions ||--o{ form_field_map : "one row per widget"
  form_definitions ||--o{ form_instances : "instantiated as"
  form_instances ||--o{ form_step_events : "audit per step"
  form_instances ||--o{ form_documents : "filled and signed"
  timeline_templates ||--o{ timeline_template_items : "seeds"
  timeline_items ||--o| form_instances : "may track"
  timeline_items ||--o| papers : "may track"
  review_artifacts ||--o{ review_findings : "split into"

  users {
    text login PK
    text email UK "the username"
    text recovery_email "personal address; recovery sign-in, also after graduation (2026-10-02)"
    text role "pending|owner - account-level only; student/professor/direction/dean are services, not roles, since 2026-09-25"
    text name
  }
  services {
    text id PK
    text service_type "student|supervisor|direction|dean_office|finance|research_office|... - a data value from a configurable catalogue, never a schema enum"
    int hierarchy_level "rank; generalizes the old return_to_seq 'must be earlier' rule"
    text parent_service_id FK "reports to, nullable at the root (e.g. the dean's office)"
    text assigned_login FK "nullable (a service can be vacant); the SAME login may back many rows - one professor, many students"
    text responsibility "free text, what this service is responsible for"
    text email "this service's own address, independent of every other service's"
    text updated_by
  }
  form_definitions {
    text id PK
    text code UK "for example mth-inscription-sujet"
    text title
    text office "decanat|srf|dsa"
    text form_type "pdf|web_form|email_only - confirmed 2026-09-25 against SRF/Decanat/PSDRC/SRH, not assumed"
    text web_form_url "set when form_type = web_form; validated for reachability, never filled or signed by this system"
    text source_url
    text submission_email "where the finished form is sent; for email_only this IS the form - may vary by sub-category"
    text submission_cc
    text pdf_sha256
    bytea pdf_bytes
    int widget_count
    text status "draft|active|stale|retired"
    text created_by
  }
  form_step_defs {
    text id PK
    text form_def_id FK
    int seq "1, 2, 3"
    text service_type "the category this step needs (e.g. 'supervisor'), resolved per form_instance by walking the owning student's services chain - never a concrete assignment at the definition level"
    bool can_fill
    bool can_modify
    bool must_sign
    bool can_return
    int return_to_seq "must be earlier"
    bool must_submit "exactly one step, the last"
    text signature_field
    text label
  }
  timeline_templates {
    text id PK
    text cycle "2 master, 3 doctorate"
    text program
    text label
  }
  timeline_template_items {
    text id PK
    text template_id FK
    int seq
    text kind "form|report|seminar|paper|thesis"
    text ref "a form code, a milestone, a contribution"
    int offset_days "from admission"
    text title
  }
  timeline_items {
    text id PK
    text owner_login FK
    text kind "form|report|seminar|paper|thesis"
    text ref
    text title
    date due_date
    text date_source "template|calendar|manual"
    text status "pending|in_progress|done|late|waived"
    text form_instance_id FK
    text paper_id FK
    text updated_by
  }
  review_artifacts {
    text id PK
    text owner_login FK
    text kind "paper-audit|thesis-audit|review-audit|submitcheck|scholareval"
    text target "a paper id, thesis, or a report"
    text produced_by "which ResearchTools agent"
    text score "as reported, never computed here"
    bytea document
    text uploaded_by
  }
  review_findings {
    text id PK
    text artifact_id FK
    text severity "critical|major|minor"
    text section
    text quote
    text recommendation
    text status "open|addressed|rejected"
    text resolution_note "required to reject"
  }
  form_field_map {
    text id PK
    text form_def_id FK
    text field_name "byte exact, never normalized"
    text field_type "text|checkbox|radio|choice|signature"
    int page
    text on_states
    text profile_key "or null"
    text literal_value "or null"
    int owner_step_seq
    bool required
  }
  form_instances {
    text id PK
    text form_def_id FK
    int current_step_seq
    text status "Draft..Rejected|Frozen"
    text owner_login FK
    date due_date
    text updated_by
  }
  form_step_events {
    text id PK
    text form_instance_id FK
    int step_seq
    text actor_login
    text action "fill|modify|sign|return|approve|submit|reopen|freeze"
    int returned_to_seq
    text reason "required for return and reject"
    text submitted_to "the destination, recorded as sent"
    text message_id "from the relay, proof of sending"
    text document_sha256
    timestamptz at
  }
  form_documents {
    text id PK
    text form_instance_id FK
    text kind "filled|signed"
    int after_step_seq
    bytea bytes
    text sha256
  }
  profile_values {
    text id PK
    text owner_login FK
    text key "student.adresse; also the career record: cycle, status, co-director, professional title, current position and employer"
    text value
    text updated_by
    timestamptz updated_at
  }
  consents {
    text id PK
    text owner_login FK "the student; only that login may write the row"
    text purpose "web_publication|grant_cv - a data value"
    text text_version "the wording shown when the box was ticked"
    text language "fr|en - which text_version the student saw"
    timestamptz granted_at "one row per grant; no row means not granted (A-2.1 art. 63.7)"
    timestamptz expires_at "the duration A-2.1 art. 53.1 requires; null only if the stated duration is 'until withdrawn'"
    timestamptz withdrawn_at "null while in force; a re-grant inserts a NEW row, so history is kept"
  }
```

`form_field_map.field_name` holds the PDF's own byte-exact widget name and is never normalized: the
probed forms carry accented, space-bearing and generic names such as `code permanent`,
`no_matricule` and `TachesAEffectuerRow1`, and two forms name the same thing differently. That is
precisely why one profile key maps to many field names.

On the ResearchTools side there is no state to model. The service holds a signing certificate and
nothing else.

---

## 12. The twenty-three units

One plan document, one branch, one issue each. Every branch is cut from its repository's `main` and
its only commit is its own plan file.

```mermaid
flowchart LR
  subgraph RTU["ResearchTools - stateless PDF mechanics"]
    RT1["RT-1 skill scaffold<br/>+ PDF ingest"]
    RT2["RT-2 widget dump<br/>+ diff"]
    RT3["RT-3 fill"]
    RT4["RT-4 sign + chain"]
    RT5["RT-5 stateless service"]
    RT6["RT-6 publications<br/>endpoint"]
    RT7["RT-7 parse cache<br/>+ corpus index"]
  end

  subgraph TTU["ThesisTracker - catalogue, rules, data, UI"]
    TT0["TT-0 routes<br/>portability"]
    TT7["TT-7 email-code<br/>authentication"]
    TT8["TT-8 catalogue<br/>+ workflow rules"]
    TT9["TT-9 profile store<br/>+ write-back"]
    TT1["TT-1 form instance<br/>entity"]
    TT2["TT-2 instance routes"]
    TT3["TT-3 service client"]
    TT10["TT-10 multi-step<br/>workflow engine"]
    TT11["TT-11 student<br/>timeline"]
    TT12["TT-12 correction<br/>plan intake"]
    TT4["TT-4 forms UI"]
    TT5["TT-5 integration"]
    TT6["TT-6 cohort report"]
  end

  RT1 --> RT2 --> RT3 --> RT4 --> RT5
  RT5 --> RT6
  RT5 --> RT7
  TT0 --> TT7
  TT0 --> TT8 --> TT9
  TT0 --> TT1 --> TT2 --> TT3 --> TT10 --> TT4 --> TT5
  TT8 --> TT2
  TT9 --> TT10
  TT7 --> TT10
  TT10 --> TT11
  TT8 --> TT11
  TT0 --> TT12
  TT11 --> TT4
  TT12 --> TT4
  TT0 --> TT6
  RT5 --> TT3
  RT5 --> TT5
  RT6 --> TT6

  classDef first fill:#FEF3C7,stroke:#B45309,color:#14181F
  classDef last fill:#F3F4F6,stroke:#9CA3AF,color:#14181F
  class TT0 first
  class RT7 last
```

**Execution order:** TT-0 first, it unblocks every ThesisTracker unit and frees the function budget.
Then TT-7, because until it lands every new user needs a GitHub account. RT-1 through RT-5 run in
parallel with TT-8 and TT-9. TT-3 needs RT-5. TT-10 needs TT-9 for the profile store and TT-7 for
the `direction` role. TT-11 needs TT-10 and TT-8, because a timeline item tracks a form instance and
reads the calendar form's values. TT-12 needs only TT-0 and can run early: it touches no form.
RT-6 and RT-7 branch off RT-5 and are independent of each other. TT-6 needs RT-6. RT-7 is on no
critical path and can land last.

| Unit | Branch | Issue | Deliverable |
|---|---|---|---|
| RT-1 | `feat/form-service-registry` (was `feat/uqac-forms-registry`) | ResearchTools #4 | `form-service` skill scaffold (was `uqac-forms`, renamed 2026-09-25) and the validated PDF-ingest contract (`%PDF` magic, size cap, https only, capped redirects). **Scope reduced:** the registry and the drift check moved to TT-8. **Delivered 2026-08-31.** |
| RT-2 | `feat/form-service-field-map` (was `feat/uqac-forms-field-map`) | ResearchTools #5 | `dump_widgets` with byte-exact names and `/AP /N` on-states, and `diff_widgets(a, b)` for drift reporting. **Scope reduced:** the map and the vocabulary are TT-8's rows. **Delivered 2026-08-31.** |
| RT-3 | `feat/form-service-filler` (was `feat/uqac-forms-filler`) | ResearchTools #6 | Stateless `fill(pdf_bytes, values, flatten_fields) -> bytes`, `NeedAppearances`, selective field locking. **Scope reduced:** no profile, no map, no stale gate. **Delivered 2026-08-31.** |
| RT-4 | `feat/form-service-signer` (was `feat/uqac-forms-signer`) | ResearchTools #7 | Stateless PAdES sign of a named field, pluggable signer, and the guarantee that a new signature preserves every previous one. **Delivered 2026-08-31.** |
| RT-5 | `feat/form-service` (was `feat/uqac-forms-service`) | ResearchTools #8 | Stateless service: `/pdf/widgets`, `/pdf/fill`, `/pdf/sign`, `/pdf/validate`. Shared-secret gate, no CORS, nothing persisted, no map volume. `/pdf/fill` uses multipart/form-data, still unconfirmed with TT-3 - settle before TT-3 codes against it. **Delivered 2026-09-25** (PR #22, merged to `main`). |
| RT-6 | `feat/publications-endpoint` | ResearchTools #9 | `scopus_api.author_documents`, cached and rate-limited `GET /publications`, approved-publisher flag. `count` capped at 25 (Scopus's own STANDARD-view ceiling). **Delivered 2026-09-25** (PR #24, merged to `main`). |
| RT-7 | `feat/corpus-index` | ResearchTools #10 | Content-addressed parse cache, deterministic chunker, injected embedder, pgvector store, opt-in build. **Implemented 2026-09-25, PR open, not yet merged.** |
| RT-9 | `feat/wp-portfolio-sync` | ResearchTools PR #50 | `wp-portfolio-sync`: one-shot migration of the frozen CCV XML into the laboratory WordPress site, for the researcher's own sections only; the supervision section is dropped. `render_phq` stays a pure function for Phase 2 (section 4). **PR open, not yet merged.** |
| TT-0 | `feat/routes-portability` | ThesisTracker #1 | Named handlers, thin Vercel dispatchers, `pg` swap, Express front door, container |
| TT-1 | `feat/forms-entity` | ThesisTracker #2 | `form_instances` entity and its additive migration; `crud.js`, `scope.js`, `auth.js` untouched |
| TT-2 | `feat/forms-routes` | ThesisTracker #3 | Owner-scoped instance routes, signing queues, binary document routes |
| TT-3 | `feat/forms-service-client` | ThesisTracker #4 | Injected-fetch client for the stateless PDF service, with a complete failure-to-status mapping |
| TT-4 | `feat/forms-ui` | ThesisTracker #5 | Step-aware Forms view, per-role queues, pre-filled fields, the rules editor for a superuser |
| TT-5 | `feat/forms-integration` | ThesisTracker #6 | Combined compose, executable acceptance checklist, Vercel decommission checklist (test harness only, never held real data) |
| TT-6 | `feat/cohort-report` | ThesisTracker #7 | Publications client method, staff-only roster walk, printable cohort report |
| TT-7 | `feat/email-code-auth` | ThesisTracker #9 | Email one-time code replaces GitHub OAuth; domain allowlist with no default; the `direction` role |
| TT-8 | `feat/form-catalogue` | ThesisTracker #10 | `form_definitions` (with `submission_email`, and `form_type`/`web_form_url` since 2026-09-25), `form_step_defs` (with `can_return`, `return_to_seq`, `must_submit`, and `service_type` replacing `actor_role` since 2026-09-25), `form_field_map`; superuser-only registration and rules editing, now extended with the `services` hierarchy editor (section 1a); the drift check in Node. **Scope change 2026-09-25:** already merged, needs revisiting for the services model (section 1a) — see the revision note above section 2. |
| TT-9 | `feat/profile-store` | ThesisTracker #11 | `profile_values` with history, pre-fill resolution, owner-scoped write-back on every fill and modify. **Scope change 2026-09-25:** already merged; the resolution that finds a form step's concrete actor now also walks a student's `services` chain (section 1a), not just `profile_values` |
| TT-10 | `feat/workflow-engine` | ThesisTracker #12 | Step instances; actor and capability enforcement; **returns with a mandatory reason**; **forced re-approval when a modification breaks an earlier signature**; signature stacking; **submission by email to the definition's address**; reopen at a named step |
| TT-11 | `feat/student-timeline` | ThesisTracker #13 | Timeline template and instantiation on admission; forms, reports, seminar, papers per contribution, thesis milestones; dates shifted from the subject-calendar form's stored values |
| TT-12 | `feat/correction-plans` | ThesisTracker #14 | Intake of ResearchTools audit artifacts; `review_findings` as a student worklist; a rejected finding needs a reason; the score is stored as reported, never recomputed |
| RT-8 | `feat/cv-build-endpoint` | ResearchTools #46 | Stateless `POST /cv/build`: narrative CV (CV-FRQ / tri-agency) with consenting HQP rows, no LaTeX compiled, nothing stored. **Delivered 2026-10-09** (PR #47, merged to `main`). |
| TT-13 | (not yet branched) | (not yet opened) | `/cv/build` client and the two separate consents (web publication on /etudiants/ and CV inclusion, A-2.1 art. 53.1). **Planned.** |

Plans live at `docs/superpowers/plans/2026-07-29-<unit>.md` on each unit's own branch. Every plan
whose scope the 2026-07-29 revision changed carries a scope-change block at the top pointing here.

---

## 13. Security and Law 25

```mermaid
flowchart TB
  subgraph PUB["Public"]
    B["Browser"]
  end
  subgraph INST["Institutional host"]
    A["ThesisTracker<br/>session token carries login only,<br/>role read from the DB per request"]
    D[("Postgres<br/>row-level ownership,<br/>student locked to own login")]
    F["PDF service<br/>no host port, stateless,<br/>constant-time secret compare"]
  end
  subgraph SEC["Secrets, environment only"]
    K1["SESSION_SECRET<br/>also keys the sign-in code HMAC"]
    K2["FORM_SERVICE_KEY"]
    K3["SCOPUS_API_KEY"]
    K4["SMTP_PASSWORD"]
  end
  MAIL[("Institutional SMTP relay")]

  B -->|"HTTPS, bearer token"| A
  B -->|"email address only,<br/>no credential"| A
  A --> D
  A -->|"private network"| F
  A -->|"one-time code"| MAIL
  K1 -.-> A
  K2 -.-> A
  K2 -.-> F
  K3 -.-> F
  K4 -.-> A

  classDef never fill:#FEE2D0,stroke:#993C1D,color:#14181F
  class SEC never
```

Binding rules, each enforced by a test or a startup check:

| Rule | Where |
|---|---|
| A student reads and writes only rows where `owner_login` equals their login; a cross-tenant id returns 404 | `scope.js`, `crud.js`, unchanged by every unit |
| Only the actor of the **current** step may act on an instance, and only within that step's capabilities | TT-10 workflow engine |
| A step without `modify` cannot overwrite a non-empty field; a step without `fill` cannot write at all | TT-10, asserted per capability |
| A modification that breaks an earlier signature's coverage **forces** a return to that signer; the instance cannot advance until they approve and re-sign | TT-10, asserted by test |
| A return may only target an **earlier** step, and needs a reason; a return with no reason is refused | TT-10 |
| The submission destination comes from `form_definitions.submission_email` and is **never accepted from the client**; only `owner` or `direction` may change it | TT-8, TT-10 |
| A submission is recorded with the destination and the relay's message id, and an instance is never marked `Submitted` without one. A second send needs an `owner` action with a reason | TT-10 |
| A rejected review finding requires a resolution note; nothing is silently closed. A ScholarEval score is stored as reported and never recomputed | TT-12 |
| The `direction` role can sign and edit rules, and can never write a form field or browse a tracker | TT-7 role, TT-8 rules routes, TT-10 capabilities |
| Only `owner` or `direction` may add a form definition or change its rules; a professor gets 403 | TT-8 |
| Only `owner` or `direction` may create a `services` row or change its `parent_service_id`, `service_type` or `hierarchy_level` (2026-09-25); a service's own `assigned_login` may edit only that row's `email`/`responsibility`, never its place in the hierarchy | TT-8 UI, asserted by test |
| A profile write-back updates the **form owner's** profile, never the editor's, and records who did it | TT-9 |
| A consent row is written only by the student it belongs to; a profile write-back never touches it | section 6a |
| Student-provided identity fields (matricule, code permanent, names, date of birth, address, phone, NAS) are written only by the student | section 6 |
| The NAS is encrypted at rest with a key outside the database, shown masked to everyone but the student, and never logged or exported | section 6 |
| No consent, no publication: the `/etudiants/` page and any CV list only students whose consent for that purpose is in force | section 6a |
| `POST /cv/build` refuses (422) any student row with no CV consent, whatever its dates, naming the row index, never the name. The funder's window (`cv_window_years` per portal variant: 6 NSERC/tri-agency, 5 FRQ) only splits recent from archive (decision of 2026-10-08) | RT-8 |
| No student data are stored on the ResearchTools side: no YAML copy, no vault copy, no cache of a request's rows | RT-8, RT-9 |
| A new signature preserves every previous one; the chain is verifiable in step order | RT-4, asserted by test |
| A signature's intact, valid and trusted status are reported separately, never collapsed into one pass/fail | RT-5 `sign_form.validate_signatures`, asserted by test |
| An instance whose definition went stale is frozen, not silently advanced | TT-8 drift check, TT-10 gate |
| The PDF service persists nothing from a request and logs no field value | RT-5, asserted by test |
| The form service refuses to start without a shared secret of at least 32 characters, compared in constant time | RT-5 `config.load_settings`, `security.keys_match` |
| No CORS middleware anywhere on the service | server to server only |
| Only an address on an approved institutional domain may sign in; the allowlist has **no default** and the app refuses to start when empty | TT-7 `email-policy.allowedDomains`, called in `createApp()` |
| A sign-in code is stored only as `HMAC-SHA256(code, SESSION_SECRET)`, single use, 10 minutes, 5 attempts, rate limited | TT-7 `login-codes.js` |
| The code request answers identically whether or not the account exists, and all invalid-code reasons return one body | TT-7, asserted by test |
| A personal address can never sign in; rebinding an institutional address is an `owner` action | TT-7 |
| Downloads are HTTPS only, magic-byte validated, size capped, redirect capped | TT-8 ingest, RT-1 contract |
| Stored documents must start with `%PDF` and stay under the cap | TT-2 |
| No AGPL dependency in the deployable image | `deploy/form-service/requirements.txt` |
| Dependencies pinned exactly, `pip-audit --strict` before use | both requirements files |
| TLS verified against the system trust store for any remote database host | `api/_lib/db.js` |
| No email address, code, session token, profile value, or PDF byte is ever logged | asserted by tests across RT-3, RT-5, TT-2, TT-3, TT-7, TT-9 |
| CV inclusion is a separate consent from the web publication consent (A-2.1 art. 53.1); a student may be in ThesisTracker without appearing in any professor's CV | Operator, 2026-10-02; TT-13 |

Law 25 drives the runtime decision: matricules, addresses, and signed expense claims stay on the
institutional host. Vercel never held any of it (confirmed 2026-09-25), so decommissioning it closes
a test harness, not a location that carried real student data. The same reasoning chooses the mail
relay, and it is also why the PDF service is stateless: publicly-sourced code runs beside private
student data while holding none of
it.

---

## 14. Deferred and open

### Phase 3, n8n

Not dropped, deferred with explicit entry criteria. Reintroduce when any **two** hold:

1. Three or more scheduled automations exist that share credentials and need retry.
2. A non-developer must change rules without a deploy.
3. Two or more OAuth-bound external systems are in play.
4. Failed automations have become a support burden needing run history and a retry UI.

Note that criterion 2 is now **partly satisfied by design rather than by n8n**: the form rules are
editable in the UI by a superuser or the Direction, with no deploy. That was the requirement the
original specification implied, and TT-8 answers it directly. Constraints for that phase if it
arrives: self-hosted on the same UQAC host, never n8n Cloud; workflows authored from scratch and
reviewed as source, never imported; paper metadata from the `scopus` skill, never a scraper or
Google Scholar; no LLM node drafts scientific prose. Full rationale in ThesisTracker issue #8.

### Vercel decommission

**Confirmed by the professor, 2026-09-25: Vercel is a development/testing system only and never
holds real student data.** Removing it is dropping a test harness, not migrating live traffic — no
row-count verification, no read-only migration window, no user-facing cutover. Checklist (TT-5,
updated): stand up the institutional Docker host and its Postgres, confirm it can send mail, set
DNS, run the acceptance checklist, then delete the Vercel project. Order matters only for standing
up the real target; nothing needs to survive a transition since nothing real ran on Vercel to begin
with.

**The rollback is free at every step: stop the new stack.** That was already true before this
confirmation, and now doubly so: there is no live data anywhere to lose. The original step 4
(before TT-7) was repointing the GitHub OAuth callback, the one step that could not be undone by
stopping a container; TT-7 removed it, so nothing outside the Docker host has to change.

### Open items

| Item | Status | Who answers |
|---|---|---|
| Does the Décanat des études accept a PAdES cryptographic signature on a thesis form, and which certificate authority does it recognize? | **Unverified.** The signer is pluggable with a self-signed development default, so implementation proceeds. A production credential is a configuration change, not a code change. | The professor, with the Décanat |
| Does the Service des ressources financières accept a PAdES signature on an expense claim? | **Unverified**, same shape | The professor, with the SRF |
| Does either office accept a **three-signature chain** in one PDF, or do they expect a separate signature page? | **Unverified.** The engine produces a stacked PAdES chain in step order, which is the technically correct form; whether the office reads it that way is not confirmed. | The professor, same conversation |
| A relay that can send automated mail as a `uqac.ca` address, for the TT-7 sign-in codes | **Blocking.** UQAC runs Microsoft 365 (the MX is `uqac-ca.mail.protection.outlook.com`), so the ask is SMTP AUTH enabled on a service mailbox, or an app registration with `Mail.Send`. Microsoft disables SMTP AUTH per-tenant by default, so an admin has to act either way. Until this exists TT-7 cannot ship, and TT-10 waits behind it for the `direction` role | The professor, with UQAC IT |
| Which institutional Docker host, and who administers it? | **Undecided by choice.** The stack is host-agnostic | The professor, with UQAC IT |
| Phase 2: the public `/etudiants/` page fed from ThesisTracker (section 4). Which request payload, who holds the WordPress credential, the field names of the two consents, and whether the web box's wording is widened to cover every field `render_phq` prints or the payload is cut to name and project (section 6a). `render_phq` exists only in unmerged PR #50, whose own review asks whether it should exist at all; if it is removed, sections 4 and 12 change with it. The two record contracts also differ: `/cv/build` rows use English keys and re-check consent in the service, `render_phq` rows use French keys and carry no consent field, so Phase 2 relies on ThesisTracker's filter alone | **Open.** Decide before Phase 2 is built | The professor |
| The ThesisTracker copy of this file has diverged (1044 lines against 1111 on 2026-10-02) | **Open.** Copy this file to ThesisTracker `main` once the pending revisions land | The professor |
| Privacy impact assessment of ThesisTracker, which A-2.1 art. 63.5 requires for any system project handling personal information, with UQAC's access-to-information committee consulted "dès le début du projet" | **Required, not started.** Covers the consents, the profile store and the NAS | The professor, with UQAC's access-to-information committee |
| Retention of signed PDFs that carry a NAS or a date of birth, and whether UQAC's privacy officer accepts ThesisTracker as the NAS's single store | Open. The operator decided storage on 2026-10-07; it stands subject to the art. 63.5 assessment above and the officer's sign-off | The professor, with UQAC's privacy officer |
| The UQAC IT source for "an institutional address is suspended only after one year of inactivity and can be reactivated" (section 6a) | Open. Stated by the operator on 2026-10-08; the document is to be cited | The professor |
| Backup policy for the institutional Postgres | Open. A `pg_dump` cron container is the intended answer and needs no n8n | Whoever administers the host |
| Who holds the `direction` account, and does one account serve the whole Direction de programme or one per person? | Open. One per person gives a real audit trail; a shared account does not | The professor, with the Direction |

---

## 15. Where to look next

| You want | Read |
|---|---|
| The academic tooling inventory | `ResearchTools/README.md`, `ResearchTools/Architecture.md` |
| The routing table for agents, skills, commands | `ResearchTools/.claude/CLAUDE.md` |
| How to add a skill, agent, or command | `ResearchTools/docs/authoring-and-mirrors.md` |
| One unit's implementation steps | `docs/superpowers/plans/2026-07-29-<unit>.md` on that unit's branch |
| The app's own roadmap | `ThesisTracker/ROADMAP.md` |
| The acceptance checklist, once TT-5 lands | `ThesisTracker/docs/acceptance-forms.md` |
| The retirement procedure, once TT-5 lands | `ThesisTracker/docs/vercel-retirement.md` |
