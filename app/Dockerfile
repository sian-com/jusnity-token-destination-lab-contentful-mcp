FROM python:3.12-alpine
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
RUN adduser -D -H -u 10001 labapp
COPY --chown=root:root . /app
USER labapp
EXPOSE 8000 8080 9090
CMD ["python", "-u", "server.py"]
