# DecisionTrace for teams

The open-source DecisionTrace is for **one person on one machine**. It records and recalls
your own decisions: in Claude Code, Claude Desktop, Cursor, your own agents built with the
SDKs, and agents on the same machine that send OpenTelemetry traces. Everything it runs
listens on this machine only (`127.0.0.1`), and it has no shared server of its own.

When several people, or agents on several machines, should share one decision store, use
the **Liquicent team version** of DecisionTrace. It is built on the same open record format,
so what you record today on your own machine can be brought in later.

| | Open source (this project) | Liquicent team version |
|---|---|---|
| Who uses it | One person, on one machine | A team or company |
| Where decisions are kept | A local store on your machine | One shared store, hosted by Liquicent or run in your own infrastructure |
| Sign-in | None needed | A sign-in for each person |
| Who did what | Your own decisions | Every decision tied to the person and agent who made it |
| Dashboard and audit views | Command line (`dt log`, `dt why`, `dt ask`) | Yes |
| Claude.ai and ChatGPT workspace connectors | No | Yes |
| Licence | Apache-2.0 | Commercial |

## Already on the team version?

If your team uses DecisionTrace Cloud, send what you record on your machine to it with
`dt login` and `dt sync`. See [Sync to DecisionTrace Cloud](cloud-sync.md).

## Talk to us

- Book a 30-minute call: [cal.com/praveenvsingh/30min](https://cal.com/praveenvsingh/30min)
- Or visit [liquicent.com](https://liquicent.com)

## Used the shared server before?

Releases up to 0.1.2 included `dt mcp --http` with a shared token and a Docker setup in
`deploy/self-hosted-mcp/`. They were removed in 0.2.0. Your recorded decisions are not
affected: the store stays where it is, and `dt export` gives you every record. See
[Upgrading](upgrading.md#to-020-one-person-on-one-machine) for what changed.
