# DecisionTrace MCP server over stdio, for MCP directories that build and inspect servers
# (Glama, the Docker MCP Catalog). For a shared team server over HTTP, use
# deploy/self-hosted-mcp/Dockerfile instead.
#   docker build -t decisiontrace .
#   docker run -i --rm -v decisiontrace:/data decisiontrace
FROM python:3.12-slim

LABEL io.modelcontextprotocol.server.name="io.github.Liquicent/decisiontrace"

RUN useradd --create-home --uid 10001 dt && mkdir -p /data && chown dt /data
COPY . /src
RUN pip install --no-cache-dir /src && rm -rf /src

USER dt
ENV DT_HOME=/data
VOLUME ["/data"]

ENTRYPOINT ["liquicent-decisiontrace"]
