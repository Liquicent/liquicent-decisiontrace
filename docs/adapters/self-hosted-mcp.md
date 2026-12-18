# Self-hosted MCP server (removed)

The shared, token-protected MCP server (`dt mcp --http` with `--token`, and the Docker setup
in `deploy/self-hosted-mcp/`) was removed in 0.2.0. The open-source DecisionTrace
now runs for one person on one machine.

- To share decisions across a team, see [DecisionTrace for teams](../teams.md).
- `dt mcp --http` still works on this machine only, for local MCP clients that speak HTTP:
  see [MCP](mcp.md#local-http).
- What changed and what to do: [Upgrading](../upgrading.md#to-020-one-person-on-one-machine).
