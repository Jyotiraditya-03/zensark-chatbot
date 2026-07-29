# Zoho Admin Connection Setup (one-time)

This chatbot is adding an **internal login** (email + a chatbot-only password,
no redirect to Zoho) so employees don't have to complete a Zoho sign-in
every time. To still fetch real leave/profile data from Zoho People on
their behalf, the backend needs **one privileged, org-wide connection** —
generated once by whoever administers the Zoho org (needs Administrator
role in Zoho People, since that's what makes the People API return
org-wide data instead of just one person's).

This connection is **only** used server-side to look up employee records
by ID. It is never exposed to employees, never sent to the browser, and is
encrypted at rest the same way individual login tokens already are.

## What you're generating

A **Self Client** token in Zoho's API Console — this is Zoho's supported
way to get an OAuth token for server-to-server access without a browser
redirect loop. It's a one-time, ~5-minute process.

## Steps

1. Go to the API Console for your data center:
   - `https://api-console.zoho.com/` (or `.in` / `.eu` / `.com.cn` / `.jp` —
     whichever matches the org's existing Zoho account, same as
     `ZOHO_ACCOUNTS_BASE_URL` in this project's `.env`)
   - Sign in with an account that has **Administrator** role in Zoho People.

2. Click **Add Client** → **Self Client**. Accept the terms if prompted.

3. Go to the **Generate Code** tab for that Self Client. Fill in:
   - **Scopes** (copy exactly):
     ```
     AaaServer.profile.READ,ZOHOPEOPLE.leave.READ,ZOHOPEOPLE.employee.READ,ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.leave.CREATE,ZOHOPEOPLE.attendance.CREATE,ZOHOPEOPLE.forms.UPDATE
     ```
     (`.leave.CREATE` / `.attendance.CREATE` were added for the HR portal's
     leave-application/approval and attendance-regularization features;
     `.forms.UPDATE` for the employee self-service profile edit
     (`update_employee_profile`) — **unconfirmed**, same caveat as the
     other write endpoints in `zoho_people_client.py`: if this exact scope
     name turns out wrong, a profile-update attempt will fail the same way
     described in Troubleshooting below, and the real scope name will need
     confirming from whatever error Zoho returns. Since
     `mcp_server/identity.py` prefers this admin connection over any
     individual employee's token for every tool call, **this Self Client is
     what actually performs every write** in the common case — regenerating
     it without the write scopes above would make Apply Leave / Approve /
     Regularize / profile updates fail for everyone, not just internal-login
     users.)
   - **Time Duration**: 10 minutes (the code only needs to live long enough
     for step 5 below — it is not the long-lived credential).
   - **Scope Description**: something like `Zensark chatbot admin connection`.
   - Click **Create**.

4. Copy the **Code** shown (looks like a long string, not a URL). It
   expires in the time window you picked in step 3 — do step 5
   immediately.

5. Exchange that code for a refresh token. From a terminal with `curl`
   (or Postman), run:

   ```bash
   curl -X POST "https://accounts.zoho.com/oauth/v2/token" \
     -d "grant_type=authorization_code" \
     -d "client_id=<CLIENT_ID from the API Console>" \
     -d "client_secret=<CLIENT_SECRET from the API Console>" \
     -d "code=<the Code from step 4>"
   ```

   (Swap `accounts.zoho.com` for your data center's accounts domain if
   different.)

   The response is JSON containing an `access_token` and, importantly, a
   `refresh_token`. The access token expires in ~1 hour; the **refresh
   token does not expire** (until revoked) — that's the one we need.

6. Send back **all four values**, over a secure channel (not plaintext
   chat/email if avoidable):
   - `refresh_token` from step 5
   - the Self Client's own `client_id` and `client_secret` (from its
     **Client Secret** tab) — a refresh_token only works against the exact
     client that issued it, so these are required, not optional
   - the data center's accounts domain you used (e.g. `accounts.zoho.com`)
   - confirmation that the signed-in account has Administrator role in
     Zoho People

These map to `ZOHO_ADMIN_REFRESH_TOKEN`, `ZOHO_ADMIN_CLIENT_ID`, and
`ZOHO_ADMIN_CLIENT_SECRET` in this project's config — all separate from
`ZOHO_CLIENT_ID`/`ZOHO_CLIENT_SECRET` (those belong to the Server-based
Application used for the employee login redirect, a different registered
app from the Self Client).

## What happens to this token

- Stored encrypted (Fernet, same `TOKEN_ENCRYPTION_KEY` already protecting
  individual employee tokens) in a single dedicated slot, never written to
  disk or logs.
- Used only by the backend to answer "how many leaves do I have" /
  "what's my profile" / admin dashboard-style questions for employees
  using the new internal login — never surfaced to any client.
- Revocable at any time from the Zoho API Console (Self Client → Revoke)
  if it ever needs to be rotated — the app will simply fail those lookups
  loudly until a new one is supplied, exactly like today's per-employee
  token expiry handling.

## Troubleshooting: "Invalid OAuth Scope" errors

**Symptom**: a write action (apply for leave, cancel a request, approve/
reject, regularize attendance, update profile) fails, and the backend log
(not what the user sees — see `mcp_server/server.py`'s error sanitization)
shows something like:

```
Leave application failed: HTTP 401 {"response":{"message":"Error occurred","uri":"/api/forms/json/leave/insertRecord","errors":{"code":7218,"message":"Invalid OAuth Scope."},"status":1}}
```

**What this means**: the admin connection's current refresh token was
issued without the scope that specific write needs. This is confirmed —
Zoho's error code `7218` / message `"Invalid OAuth Scope."` on any People
API write is specifically this.

**Why editing `ZOHO_SCOPES` in `.env`/`config.py` does NOT fix it**: that
variable only feeds the *employee* OAuth login redirect
(`auth/oauth.py`) — it has zero effect on the admin connection. A Zoho
refresh token's granted scopes are fixed at the moment its authorization
**code** was exchanged (step 5 above) and can never be widened by a later
refresh call. The only fix is generating a **brand-new refresh token**
with the full scope list, via the same Self Client:

1. In the API Console, open the **existing** Self Client whose Client ID
   matches this project's current `ZOHO_ADMIN_CLIENT_ID` — you do not need
   to click "Add Client" again; `client_id`/`client_secret` normally stay
   the same, only the refresh token changes.
2. Go to its **Generate Code** tab again and enter the **full** scope
   string from step 3 above (including whichever new scope prompted this —
   e.g. `.leave.CREATE`, `.attendance.CREATE`, `.forms.UPDATE`).
3. Create a short-lived code (10 minutes), then immediately repeat step 5
   above (the `curl`/Postman token exchange) to get a new `refresh_token`.
4. Replace **only** `ZOHO_ADMIN_REFRESH_TOKEN` in the environment/secrets
   with this new value — `ZOHO_ADMIN_CLIENT_ID`/`ZOHO_ADMIN_CLIENT_SECRET`
   don't change if you reused the same Self Client.
5. **Restart/redeploy the backend.** `config.py` reads environment
   variables once at process startup (`load_dotenv()` + `os.getenv()`) —
   updating the secret without restarting leaves the old, still-
   insufficiently-scoped token active in memory.
6. Retry the action that failed and confirm the error is gone. Once
   confirmed, you can revoke the old code/token from the API Console —
   only one refresh token is meant to be active in this app's config at a
   time.

## If this ever needs to be regenerated

Same procedure as the Troubleshooting steps above: reuse the **existing**
Self Client (matching the current `ZOHO_ADMIN_CLIENT_ID`) and re-run its
Generate Code tab with the full current scope list — there's no need to
create a new Self Client unless you deliberately want to rotate to a new
`client_id`/`client_secret` too. There's no limit on how many times a Self
Client can issue a new code/refresh token; only one is ever active in the
app's config at a time.
