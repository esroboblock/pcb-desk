FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY migrations migrations
COPY alembic.ini database.py app.py demo.py samples.py virtual_mail.py mail.js mail.css guest.html index.html ./
USER nobody
CMD ["python", "app.py"]
