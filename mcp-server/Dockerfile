FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    KANBAN_API_URL=http://backend:8000 \
    MCP_PORT=9000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py oauth_provider.py .

EXPOSE 9000

# TCP-level health check: the /mcp endpoint requires an API key, so probe the
# socket rather than the protocol.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import socket,sys; sys.exit(0 if socket.create_connection(('127.0.0.1',9000),2) else 1)"

CMD ["python", "server.py"]
