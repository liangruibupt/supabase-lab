# AgentCore Runtime container for the read-only TiDB MCP server (phase 2 builds
# and pushes it; nothing is deployed in phase 1). Runtime defaults to ARM64 and
# expects the MCP endpoint on 0.0.0.0:8000/mcp.
FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
ENV TIDB_MCP_HOST=0.0.0.0 \
    TIDB_MCP_PORT=8000 \
    TIDB_SECRET_ID=oss-intel/tidb-ro
EXPOSE 8000
USER 1000
CMD ["python", "server.py"]
