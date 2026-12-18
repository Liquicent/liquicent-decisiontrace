# Sync to DecisionTrace Cloud

DecisionTrace Cloud is the [Liquicent team version](teams.md) of DecisionTrace: one shared
store and dashboard for a team, with a sign-in for each person. If your team uses it, two
commands send the decisions you record on your machine there. If it doesn't, skip this page:
the open-source DecisionTrace works fully offline and without an account.

Nothing is sent until you run `dt sync`. Your local store stays exactly as it is, and you
keep recording, recalling and exporting whether you are signed in or not.

## 1. Sign in

Your team admin gives you the server address. Then:

```bash
dt login --server https://cloud.example.com
```

`dt login` prints a short code and a link. Open the link, sign in with your work email if
asked, and approve the code. The terminal then says which team you joined.

- The address must start with `https://`. Plain `http://` works only for a server on your
  own machine (`localhost`).
- Instead of `--server`, you can set `DT_CLOUD_SERVER`, or add this to
  `~/.decisiontrace/config.toml`:

  ```toml
  [cloud]
  server = "https://cloud.example.com"
  ```

- The sign-in token is kept in `cloud-credentials.json` in your store directory, readable by
  you only. It is never written into your records or exports.

## 2. Send your records

```bash
dt sync
```

`dt sync` asks the server which of this machine's records it already has, then sends the
rest, oldest first, in batches of up to 1,000. Each record goes exactly as `dt export`
writes it, with its hash-chain fields, so the server can check that nothing was edited and
nothing was left out. Run it as often as you like: a second run sends only what is new, and
if a run stops halfway, the next one carries on from there.

Before sending, `dt sync` moves any queued Claude Code events into the store, so the
decisions from your last session go too.

To see where things stand without sending anything:

```bash
dt sync --status
```

It shows the team, how many of this machine's records the server has, how many are waiting,
and the team's usage this month (agents, decisions, people) against its plan.

## When the team reaches its plan

The server counts agents, decisions and people for the whole team each month.

- **Near a limit**, `dt sync` prints the server's note and keeps sending.
- **Past a limit**, the team has a grace period in which everything keeps working, and
  `dt sync` prints until when.
- **After the grace period**, the server pauses uploads that go past the plan. `dt sync`
  says so, prints the server's message about paying, and exits with code 3. The records it
  couldn't send stay on your machine and go up in order the next time you run `dt sync`
  after the team pays or removes an agent.

## Problems

| Message | What to do |
|---|---|
| Not signed in | Run `dt login --server <address>`. |
| Couldn't reach the server | Nothing was sent. Run `dt sync` again when you're online. |
| The server no longer accepts this machine's sign-in | Your device was signed out in the dashboard. Run `dt logout`, then `dt login`. |
| This store doesn't contain the last record the server has | You are syncing from a different store than the one that signed in. Use the same `--home` / `DT_HOME`, or run `dt logout` and `dt login` to add this store as a new device. |
| The server refused the upload | Run `dt verify`. The server checks every record's hash and only takes records that follow on from what it already has. |

## Sign out

```bash
dt logout
```

This revokes the machine's sign-in on the server and deletes the token. Your local records
stay. If the server can't be reached, the token is still deleted, and a team owner or admin
can revoke the device in the dashboard's settings.
