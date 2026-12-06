"""Deletion rules declared by the contacts schema."""

import sqlite3
from contextlib import closing

from mailerlm.contacts.schema import CONFIRMATION_MIGRATION, MIGRATION


def test_deleting_a_list_preserves_consent_history_and_other_memberships():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(MIGRATION)
        connection.executescript(CONFIRMATION_MIGRATION)
        now = "2026-12-06T12:00:00"
        connection.execute(
            "INSERT INTO contact (id, email, created_at) VALUES (1, ?, ?)",
            ("ada@example.com", now),
        )
        connection.executemany(
            "INSERT INTO mailing_list (id, name, created_at) VALUES (?, ?, ?)",
            [(1, "book-interest", now), (2, "updates", now)],
        )
        connection.executemany(
            "INSERT INTO membership (contact_id, list_id, status, status_changed_at) "
            "VALUES (1, ?, 'subscribed', ?)",
            [(1, now), (2, now)],
        )
        connection.executemany(
            "INSERT INTO membership_event "
            "(id, contact_id, list_id, list_name, previous, new, how, at) "
            "VALUES (?, 1, ?, ?, 'pending', 'subscribed', 'reply', ?)",
            [(1, 1, "book-interest", now), (2, 2, "updates", now)],
        )

        connection.execute("DELETE FROM mailing_list WHERE id = 1")

        assert connection.execute(
            "SELECT contact_id, list_id, list_name, previous, new, how, at "
            "FROM membership_event ORDER BY id"
        ).fetchall() == [
            (1, None, "book-interest", "pending", "subscribed", "reply", now),
            (1, 2, "updates", "pending", "subscribed", "reply", now),
        ]
        assert connection.execute(
            "SELECT contact_id, list_id, status FROM membership ORDER BY list_id"
        ).fetchall() == [(1, 2, "subscribed")]
        assert connection.execute("SELECT id, name FROM mailing_list ORDER BY id").fetchall() == [
            (2, "updates")
        ]
        assert connection.execute("SELECT id, email FROM contact").fetchall() == [
            (1, "ada@example.com")
        ]
