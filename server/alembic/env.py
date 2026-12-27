from alembic import context

from visionguard_server import models  # noqa: F401 - registers the tables
from visionguard_server.db import Base, engine


def render_item(type_, obj, autogen_context):
    """Migrations stay independent of application code."""
    if type_ == "type" and obj.__class__.__name__ == "UTCDateTime":
        return "sa.DateTime(timezone=True)"
    return False


with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, render_item=render_item,
                      render_as_batch=connection.dialect.name == "sqlite")
    with context.begin_transaction():
        context.run_migrations()
