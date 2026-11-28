# Migrations

The prototype creates tables automatically on startup (`Base.metadata.create_all`).

When you move to PostgreSQL in production and start changing the schema, adopt Alembic:

```bash
pip install alembic
alembic init database/migrations/alembic
# in env.py: from database.models import Base; target_metadata = Base.metadata
alembic revision --autogenerate -m "describe change"
alembic upgrade head
```

The models use `JSON().with_variant(JSONB(), "postgresql")`, so JSON columns become JSONB on PostgreSQL with no code change.
