# Users and their APIs

The super admin creates, configures, and assigns APIs (use cases such as KYC or insurance) to users;
assigned users can use those APIs, manage keys, and add custom field rules for them. In the code and
the HTTP API an "API" is still called a **profile**; only the UI says "project".

## Who can do what

| | Super admin | User |
|---|---|---|
| Users, plans, global rules and settings, models, training | yes | no |
| APIs (create, edit, delete, assign access) | yes | no |
| API keys, use API, add/remove own API rules | all | on assigned APIs |
| Checks, images, customers | all | only those made under their APIs |
| Review a flagged check | yes, becomes training data | yes, on their own checks; **waits for the super admin's approval** before it is training data |

The super admin can open users' documents.

The `default` API, and any API made before this change, has no owner: only the super admin sees it.
Slugs are unique across the platform. When a user picks one that is taken, their username is added
(`kyc-sita`).

## Decisions

- A new project starts from the default rules and settings; whatever it leaves unchanged keeps following them.
- **Accounts** follow LianInbox: the super admin creates users (password generated or typed, can be made
  to change it on first sign-in), and anyone can **sign up** (Settings > Accounts switches it off). As in
  LianInbox: name, company, email, phone, industry and a password; a 7-day trial on the oldest plan (a "Free
  trial" plan with 100 checks is made if there is none); a first project, which they own; no email check.
- **Plans** hold the monthly check limit, the number of APIs and optional trial days. They are copied onto
  the user when assigned, so editing a plan never changes existing users. No payments for now.

## Build order

1. **Ownership and isolation** (done): `profiles.owner_id`, `checks.training_status`, every read and write
   limited to the signed-in user's APIs, review approval. Migration `0008`, tests in `tests/test_ownership.py`.
2. **Templates** (removed): a new project starts from the defaults.
3. **Plans and limits** (done): Plans page, a monthly check limit and an API limit per user, optional trial
   end, forced password change, sign-up switch under Settings > Accounts. Every check call is logged in
   `api_requests`; the limit counts that log, so deleting a check gives nothing back. A month is a calendar
   month in Nepal. Anything sent under a user's API counts against that user, whoever sends it.
4. **Use this API** (done): sample code (curl, Python, PHP) and a test request on each API.
5. **Dashboard and Results** (done): `/v1/stats`, `/v1/stats/results`.
6. **Reports** (done): by API and date, CSV export (`/v1/stats/export.csv`), print to PDF.

Calls refused for a wrong or missing key are not logged: there is no account to log them under.

## Guards

- A `callback_url` from someone who signed up (or a key of their project) must resolve to a public address. The
  name is checked when the check is sent, not again at delivery.
- Callbacks are delivered on their own threads, so a receiver that is down does not hold up checks.
- A project can have 50 rules of its own. A rule's regular expression is at most 255 characters and gets 0.25 s
  per document; one that runs over is not tested and the check goes to a person.
- Wrong passwords: 5 per name and 50 per address in 5 minutes.
- On a server that listens beyond this computer, whoever signs in with the default password must change it first.
- An account (or a project's key) may send 20 documents a minute (`CHECKS_PER_MINUTE`, 0 = no limit). The
  superadmin is not limited. Over the limit the answer is 429 and nothing is counted against the plan.

## Deleting data

- Deleting a project with checks asks for its name and removes the checks, images, training copies, keys and
  rules (API: `DELETE /v1/profiles/{slug}?with_checks=true`).
- Deleting a user removes the projects only they are in, in the same way. A project others share stays and one
  of them becomes its owner (API: `DELETE /v1/users/{id}?with_data=true`).
- `RETENTION_DAYS` (Settings > Limits and old data) deletes checks older than that, once an hour. Training
  copies approved by staff stay. Off by default.
- Backups still hold deleted data until they are dropped (see DEPLOY.md). The request log and the activity log
  keep names of projects and users.

## Email

With a mail server and this server's address set (Settings > Email, or `SMTP_*` and `PUBLIC_URL`):

- someone who signs up must open the emailed link before they can sign in (valid 48 hours; signing in sends a
  new one);
- "Forgot your password?" emails a link valid for 1 hour.

Without them, both are off and sign-up works at once. Accounts the superadmin creates are never asked to confirm.

## Activity log

**System > Activity** (superadmin, `GET /v1/audit`): sign-ins, failed sign-ins, and changes to projects, rules,
keys, access, users, plans, settings, models and data, with who and from which address. Passwords,
keys, secrets and document text are not recorded. Entries are never edited or deleted by the app.

## Not built

- No per-minute limit on reading results, only on sending documents.
- The Docker image runs as root.

## Overview across projects

A user's **Overview** section (Dashboard, Results, Reports) covers all of their projects together; each project's
workspace shows its own.

## Project workspace, rules and roles

Each project has its own pages at `/projects/<slug>/...`: Overview, Verify, Checks, Review, Customers, Reports,
Rules, API & keys. Users work only there; the superadmin also keeps the all-projects menus.

Everyone the superadmin assigns to a project has full access to it: running checks, review decisions, deleting
checks, API keys, selfie links and the project's own rules. (The owner, reviewer and viewer roles are stored but
not applied.)

Selfie checks are a separate module: a user has them only if the superadmin allows it (see [SELFIE.md](SELFIE.md)).

A user sees and manages only the API keys they created; the superadmin sees all of them. A key's checks count
against its creator's plan, and the key stops working when that person loses access to the project.

An assigned user can change everything on its Rules page: confidence bars, face matching, every rule
(on or off, value, severity), accepted documents, the text reader and the callback secret, and can add or remove
project rules. This includes making the checks looser, for that project only. Platform defaults, other projects,
the project's name and who has access stay with the superadmin.

