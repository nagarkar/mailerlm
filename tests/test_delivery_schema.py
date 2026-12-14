"""Delivery constraints exercised against the declared migration."""

import sqlite3
from contextlib import closing

import pytest

from mailerlm.delivery.schema import MIGRATION


def test_an_email_is_unique_within_a_send_but_can_receive_another_send():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        # Only parent keys are needed to exercise the delivery constraint.
        connection.executescript(
            "CREATE TABLE campaign (id INTEGER PRIMARY KEY);"
            "CREATE TABLE contact (id INTEGER PRIMARY KEY);"
        )
        connection.executescript(MIGRATION)
        connection.executemany(
            "INSERT INTO send "
            "(id, campaign_name, kind, status, subject, fingerprint, planned, created_at) "
            "VALUES (?, 'news', 'live', 'sending', 'News', 'review', 2, '2026-01-01')",
            [(1,), (2,)],
        )
        insert_delivery = (
            "INSERT INTO delivery (send_id, email, status, updated_at) "
            "VALUES (?, ?, ?, '2026-01-01')"
        )
        connection.execute(insert_delivery, (1, "ada@example.com", "queued"))

        with pytest.raises(
            sqlite3.IntegrityError,
            match=r"UNIQUE constraint failed: delivery\.send_id, delivery\.email",
        ):
            connection.execute(insert_delivery, (1, "ada@example.com", "sent"))

        connection.execute(insert_delivery, (1, "grace@example.com", "queued"))
        connection.execute(insert_delivery, (2, "ada@example.com", "queued"))
        assert connection.execute(
            "SELECT send_id, email, status FROM delivery ORDER BY send_id, email"
        ).fetchall() == [
            (1, "ada@example.com", "queued"),
            (1, "grace@example.com", "queued"),
            (2, "ada@example.com", "queued"),
        ]
