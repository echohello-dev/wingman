"""The PostgreSQL drivers have to cover every SQLAlchemy version in range.

SQLAlchemy maps a plain postgresql:// URL to psycopg2 up to 2.0.x and to
psycopg 3 from 2.1. The backend allows both, and the Docker image installs
without a lockfile, so it resolves to whichever version is newest. The
backend used to ship psycopg2 only, so a fresh image failed against a real
PostgreSQL with ModuleNotFoundError while the test suite, which runs on
SQLite, stayed green.

Creating the engine imports the driver, so these tests fail the moment the
matching driver is missing.
"""
import psycopg
import psycopg2
from sqlalchemy import create_engine

DATABASE_URL = "postgresql://wingman:wingman@postgres:5432/wingman"


def test_both_postgres_drivers_are_installed():
    assert psycopg.__version__
    assert psycopg2.__version__


def test_the_plain_postgres_url_resolves_to_an_installed_driver():
    engine = create_engine(DATABASE_URL)
    assert engine.dialect.driver in {"psycopg", "psycopg2"}
    assert engine.dialect.dbapi.__name__ in {"psycopg", "psycopg2"}
