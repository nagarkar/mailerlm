"""Direct checks that synchronizing person drafts preserves manual edits."""

import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from mailerlm.campaigns import drafts


@pytest.mark.parametrize(
    ("subject", "body"),
    [("Edited subject", "Original body"), ("Original subject", "Edited body")],
)
@pytest.mark.parametrize("in_audience", [True, False])
def test_sync_preserves_each_kind_of_edit(subject, body, in_audience):
    created = datetime(2026, 1, 1)
    refreshed = datetime(2026, 1, 3)
    with closing(sqlite3.connect(":memory:")) as connection:
        # Only the tables and columns used by sync and its campaign lookup.
        connection.executescript(
            """
            CREATE TABLE campaign (id INTEGER PRIMARY KEY, name TEXT UNIQUE);
            INSERT INTO campaign VALUES (1, 'letter');
            CREATE TABLE person_draft (
                campaign_id INTEGER NOT NULL,
                contact_id INTEGER NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                made_subject TEXT NOT NULL,
                made_body TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (campaign_id, contact_id)
            );
            """
        )
        drafts.sync(
            connection,
            "letter",
            [drafts.Made(i, "Original subject", "Original body") for i in (1, 2)],
            set(),
            now=lambda: created,
        )
        connection.execute(
            "UPDATE person_draft SET subject = ?, body = ?, updated_at = ? WHERE contact_id = 1",
            (subject, body, "2026-01-02T00:00:00"),
        )
        before = connection.execute("SELECT * FROM person_draft WHERE contact_id = 1").fetchone()
        made = [drafts.Made(i, "New subject", "New body") for i in (1, 2)]
        result = drafts.sync(
            connection, "letter", made if in_audience else [], set(), now=lambda: refreshed
        )
        assert (
            connection.execute("SELECT * FROM person_draft WHERE contact_id = 1").fetchone()
            == before
        )
        control = connection.execute(
            "SELECT subject, body, made_subject, made_body, created_at, updated_at "
            "FROM person_draft WHERE contact_id = 2"
        ).fetchone()
        if in_audience:
            assert result == drafts.SyncResult((), (2,), (1,), (), ())
            assert control == (
                "New subject",
                "New body",
                "New subject",
                "New body",
                "2026-01-01T00:00:00",
                "2026-01-03T00:00:00",
            )
        else:
            assert result == drafts.SyncResult((), (), (), (2,), (1,))
            assert control is None
