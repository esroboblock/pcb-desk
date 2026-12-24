FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY migrations migrations
COPY backend backend
COPY frontend frontend
COPY alembic.ini database.py app.py history.py identity.py sheet.py spec.py process.py preview.py demo.py samples.py virtual_mail.py mail_store.py mail_sync.py index.html sheet.js related.js order.js spec.js spec.css process.js process.css search.js mail.js mail.css guest.html ./
USER nobody
CMD ["python", "app.py"]
