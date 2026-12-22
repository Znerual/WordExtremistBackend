# Dockerfile
# Python 3.12 or newer: app/logging_config.json configures a QueueHandler,
# which older versions of logging.config cannot do.
FROM python:3.12-slim

WORKDIR /app

COPY ./requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY ./app /app/app

# Settings (JWT_SECRET_KEY, POSTGRES_DATABASE_URL, ...) come from the environment
# at run time, e.g. `docker run --env-file .env`. Never copy .env into the image.

# Expose the port uvicorn will run on
EXPOSE 8000

# Command to run uvicorn
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
