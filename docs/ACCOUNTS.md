# Users and their APIs

The super admin creates, configures, and assigns APIs (use cases such as KYC or insurance) to users;
assigned users can use those APIs, manage keys, and add custom field rules for them. In the code and
the HTTP API an "API" is still called a **profile**; only the UI says "API".

## Who can do what

| | Super admin | User |
|---|---|---|
| Users, plans, global rules and settings, models, training, templates | yes | no |
| APIs (create, edit, delete, assign access) | yes | no |
| API keys, use API, add/remove own API rules | all | on assigned APIs |
| Checks, images, customers | all | only those made under their APIs |
| Review a flagged check | yes, becomes training data | yes, on their own checks; **waits for the super admin's approval** before it is training data |

The super admin can open users' documents.

The `default` API, and any API made before this change, has no owner: only the super admin sees it.
Slugs are unique across the platform. When a user picks one that is taken, their username is added
(`kyc-sita`).

## Decisions

- **Templates** are copied when an API is made. Editing a template never changes existing APIs. Anything
  a template or API leaves unset still follows the global rules and settings.
- **Accounts** follow LianInbox: the super admin creates users (password generated or typed, can be made
  to change it on first sign-in), and there is public sign-up behind a switch that is **off by default**
  (no email check or HTTPS yet).
- **Plans** hold the monthly check limit, the number of APIs and optional trial days. They are copied onto
  the user when assigned, so editing a plan never changes existing users. No payments for now.

## Build order

1. **Ownership and isolation** (done): `profiles.owner_id`, `checks.training_status`, every read and write
   limited to the signed-in user's APIs, review approval. Migration `0008`, tests in `tests/test_ownership.py`.
2. **Templates** (done): super admin edits them (replaces the fixed presets); users start an API from one. Migration `0009`, `app/routes/templates.py`.
3. **Plans and limits** (done): Plans page, a monthly check limit and an API limit per user, optional trial
   end, forced password change, sign-up switch under Settings > Accounts. Every check call is logged in
   `api_requests`; the limit counts that log, so deleting a check gives nothing back. A month is a calendar
   month in Nepal. Anything sent under a user's API counts against that user, whoever sends it.
4. **Use this API** (done): sample code (curl, Python, PHP) and a test request on each API.
5. **Dashboard and Results** (done): `/v1/stats`, `/v1/stats/results`.
6. **Reports** (done): by API and date, CSV export (`/v1/stats/export.csv`), print to PDF.

Calls refused for a wrong or missing key are not logged: there is no account to log them under.

## Before public sign-up is switched on

- `callback_url` can point anywhere the server can reach (SSRF). Block private and loopback addresses.
- One GPU and one queue: add a per-user rate limit.
- Serve over HTTPS.
