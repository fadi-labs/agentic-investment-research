"""PostgreSQL access: the connection and the start-up step."""

import logging

# Here, before any module imports Alembic, which logs several lines without content
# at INFO while it loads and on every command
logging.getLogger("alembic").setLevel(logging.WARNING)
