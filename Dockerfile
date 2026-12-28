# For hosting. Not needed to run on your own computer.
FROM python:3.12-slim
WORKDIR /srv
COPY backend/requirements.txt backend/requirements-postgres.txt ./backend/
RUN pip install --no-cache-dir -r backend/requirements-postgres.txt
COPY backend ./backend
COPY frontend/public ./frontend/public
RUN useradd --create-home appuser && chown -R appuser /srv
USER appuser
# Hosts such as Render say which port to listen on through PORT. Without it the app uses 8000.
ENV PORT=8000
EXPOSE 8000
HEALTHCHECK CMD python -c "import os, urllib.request; urllib.request.urlopen('http://localhost:' + os.environ.get('PORT', '8000') + '/api/health')"
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --app-dir /srv/backend --host 0.0.0.0 --port ${PORT:-8000}"]
