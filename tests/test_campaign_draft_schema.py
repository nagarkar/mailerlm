"""Focused checks for person-draft database constraints."""

import sqlite3
from contextlib import closing

from mailerlm.campaigns.schema import DRAFT_MIGRATION


def test_deleting_campaign_removes_only_its_person_drafts():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        # Only the parent keys are needed to exercise this migration's constraint.
        connection.executescript(
            """
            CREATE TABLE campaign (id INTEGER PRIMARY KEY);
            CREATE TABLE contact (id INTEGER PRIMARY KEY);
            INSERT INTO campaign (id) VALUES (1), (2);
            INSERT INTO contact (id) VALUES (1);
            """
        )
        connection.executescript(DRAFT_MIGRATION)
        connection.executemany(
            """
            INSERT INTO person_draft (
                campaign_id, contact_id, subject, body,
                made_subject, made_body, created_at, updated_at
            ) VALUES (?, 1, 'Subject', 'Body', 'Subject', 'Body',
                      '2026-11-29T09:00:00', '2026-11-29T09:00:00')
            """,
            [(1,), (2,)],
        )
        assert connection.execute("SELECT COUNT(*) FROM person_draft").fetchone() == (2,)

        connection.execute("DELETE FROM campaign WHERE id = ?", (1,))

        assert connection.execute(
            "SELECT campaign_id, contact_id, subject, body FROM person_draft"
        ).fetchall() == [(2, 1, "Subject", "Body")]
        assert connection.execute("SELECT id FROM campaign").fetchall() == [(2,)]
        assert connection.execute("SELECT id FROM contact").fetchall() == [(1,)]
