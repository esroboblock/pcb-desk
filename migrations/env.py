from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from database import connect

# 웹과 동일한 psycopg 접속 정보를 사용한다. SQLAlchemy는 Alembic 연결에만 사용한다.
engine = create_engine("postgresql+psycopg://", creator=connect, poolclass=NullPool)
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
