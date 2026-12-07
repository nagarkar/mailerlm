"""test lists: the flag on a list, and the "Testing: " subject for every reader reached through one."""

import sqlite3

import pytest

from mailerlm import api, cli, store
from mailerlm.campaigns import audience
from mailerlm.delivery.sender import FakeSender
from mailerlm.errors import MailerlmError


@pytest.fixture
def world(tmp_path, monkeypatch):
    env_file = tmp_path / "env" / ".env"
    env_file.parent.mkdir()
    api.setup(env_file=env_file, workspace_pointer=str(tmp_path / "ws"))
    monkeypatch.setenv("MAILERLM_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setattr(api.paths, "config_path", lambda: tmp_path / "config.toml")
    fake = FakeSender()
    monkeypatch.setattr(api, "sender_for_tests", fake)
    api.settings_save("Ann", "ann@mail.example.com", "ann+b@example.com", "1 Main St")
    api.lists_add("book-interest")
    api.lists_add("Testing")
    api.lists_test("Testing")
    api.campaigns_create("c", "confirmation")
    api.campaigns_save(
        "c", {"subject": "News on {{ book_title }}", "variables": {"book_title": "The Book"}}
    )
    api.contacts_import_text("Ada Lovelace: ada@example.com", "Testing")
    api.contacts_import_text("Grace Hopper: grace@example.com", "book-interest")
    return fake


@pytest.mark.parametrize("size", [1, 20])
@pytest.mark.parametrize("tags", [(), ("reader", "vip", "reader"), ("absent",)])
def test_audience_tag_checks_use_one_query(world, size, tags):
    addresses = [f"candidate{i:02d}@example.com" for i in range(size)]
    api.contacts_import_text("\n".join(addresses), "Testing")
    with api._transaction() as connection:
        ids = dict(connection.execute("SELECT email, id FROM contact"))
        connection.execute(
            "UPDATE membership SET status = 'subscribed' WHERE contact_id = ?",
            (ids["ada@example.com"],),
        )
        connection.executemany(
            "INSERT INTO tag (contact_id, name) VALUES (?, ?)",
            [
                (ids[address], tag)
                for i, address in enumerate(addresses)
                for tag in (("reader", "vip") if i % 2 == 0 else ("reader",))
            ],
        )
        statements = []
        connection.set_trace_callback(statements.append)
        try:
            found = audience.resolve(connection, ("Testing",), tags, "confirmation")
        finally:
            connection.set_trace_callback(None)
    expected = tuple(
        address
        for i, address in enumerate(addresses)
        if not tags or (tags[0] == "reader" and i % 2 == 0)
    )
    skipped = {"status subscribed": 1}
    if len(expected) < size:
        skipped["missing a tag"] = size - len(expected)
    assert found == audience.Audience(
        expected, tuple(ids[address] for address in expected), skipped
    )
    assert len([sql for sql in statements if sql.lstrip().upper().startswith("SELECT")]) == 1


def _flags() -> dict[str, bool]:
    return {item["name"]: item["test"] for item in api.lists_show()["lists"]}


def test_a_list_is_marked_as_a_test_list_and_unmarked(world):
    assert _flags() == {"Testing": True, "book-interest": False}
    assert api.lists_test("Testing", clear=True)["test"] is False
    assert _flags()["Testing"] is False


def test_a_dry_run_marks_nothing_and_an_unknown_list_names_the_fix(world):
    assert api.lists_test("book-interest", dry_run=True)["test"] is True
    assert _flags()["book-interest"] is False
    with pytest.raises(MailerlmError, match="mailerlm lists add nope"):
        api.lists_test("nope")


def test_renaming_a_list_keeps_the_flag(world):
    api.lists_edit("Testing", "Trial")
    assert _flags()["Trial"] is True


def test_the_listing_shows_the_flag(world):
    text = cli.format_board(api.lists_show(), as_json=False)
    lines = {line.split(":")[0].strip(): line for line in text.splitlines()}
    assert "[test list]" in lines["Testing"] and "[test list]" not in lines["book-interest"]


def test_a_send_to_a_test_list_carries_the_prefix_and_the_stored_subject_stays(world):
    api.campaigns_save("c", {"lists": ["Testing"]})
    plan = api.sends_plan("c")
    assert plan["subject"] == "Testing: News on The Book" and plan["by_list"][0]["testing_prefix"]
    assert api.campaigns_check("c")["subject"] == "Testing: News on The Book"
    assert api.campaigns_preview("c", write_files=False)["subject"] == "Testing: News on The Book"
    board = api.sends_start("c", plan["fingerprint"])
    assert [(m.to, m.subject) for m in world.sent] == [
        ("ada@example.com", "Testing: News on The Book")
    ]
    assert api.sends_status(board["send"])["send"]["subject"] == "Testing: News on The Book"
    assert api.campaigns_get("c")["campaign"]["subject"] == "News on {{ book_title }}"


@pytest.mark.parametrize(
    ("subject", "value", "expected"),
    [
        ("{{ book_title }}", "Testing: News", "Testing: News"),
        ("{{ book_title }}", "testing: News", "testing: News"),
        ("{{- book_title }}", "News", "Testing: News"),
    ],
)
def test_the_test_prefix_is_applied_after_subject_variables_are_filled(
    world, subject, value, expected
):
    api.campaigns_save(
        "c", {"lists": ["Testing"], "subject": subject, "variables": {"book_title": value}}
    )
    preview = api.campaigns_preview(
        "c",
        write_files=False,
        draft={
            "frame_html": "<h1>{{ subject }}</h1>{{ body_html | safe }}",
            "frame_text": "{{ subject }}\n{{ body_text }}",
        },
    )
    assert preview["subject"] == expected
    assert f"<h1>{expected}</h1>" in preview["html"]
    assert preview["text"].splitlines()[0] == expected
    plan = api.sends_plan("c")
    assert plan["subject"] == expected
    api.sends_start("c", plan["fingerprint"])
    assert [message.subject for message in world.sent] == [expected]
    assert api.campaigns_get("c")["campaign"]["subject"] == subject


def test_a_test_send_of_a_test_list_campaign_carries_the_prefix_too(world):
    api.campaigns_save("c", {"lists": ["Testing"]})
    api.sends_test("c")
    assert world.sent[0].subject == "Testing: News on The Book"


def test_a_send_to_a_real_list_has_no_prefix(world):
    api.campaigns_save("c", {"lists": ["book-interest"]})
    plan = api.sends_plan("c")
    assert plan["subject"] == "News on The Book" and not plan["by_list"][0]["testing_prefix"]
    api.sends_start("c", plan["fingerprint"])
    assert world.sent[0].subject == "News on The Book"


def test_in_a_send_to_a_test_list_and_a_real_one_only_the_test_readers_see_the_prefix(world):
    plan = api.sends_plan("c", lists=["Testing", "book-interest"])
    subjects = {row["list"]: row["subject"] for row in plan["by_list"]}
    assert subjects == {"Testing": "Testing: News on The Book", "book-interest": "News on The Book"}
    api.sends_start("c", plan["fingerprint"], lists=["Testing", "book-interest"])
    assert {(m.to, m.subject) for m in world.sent} == {
        ("ada@example.com", "Testing: News on The Book"),
        ("grace@example.com", "News on The Book"),
    }


def test_the_same_campaign_moves_from_the_test_list_to_the_real_one(world):
    api.campaigns_save("c", {"lists": ["Testing"]})
    api.sends_start("c", api.sends_plan("c")["fingerprint"])
    api.campaigns_save("c", {"lists": ["book-interest"]})
    plan = api.sends_plan("c")
    assert plan["can_send"] and plan["subject"] == "News on The Book"


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Hello", "Testing: Hello"),
        ("Testing: Hello", "Testing: Hello"),
        ("testing:  Hello", "testing:  Hello"),
        ("  Hello", "Testing: Hello"),
        ("Testing the waters", "Testing: Testing the waters"),
        ("", ""),
        ("   ", "   "),
    ],
)
def test_the_prefix_is_added_once_and_never_to_an_empty_subject(subject, expected):
    assert audience.test_subject(subject) == expected


def test_an_older_database_gains_the_flag_and_keeps_its_lists(tmp_path):
    path = tmp_path / "x.sqlite"
    older = store.MIGRATIONS[: store.MIGRATIONS.index(store.contacts_schema.TEST_LIST_MIGRATION)]
    connection = store.initialize(path, older)
    connection.execute("INSERT INTO mailing_list (name, created_at) VALUES ('old', '2026-10-10')")
    connection.close()
    connection = store.open_store(path)
    assert connection.execute("SELECT name, is_test FROM mailing_list").fetchall() == [("old", 0)]
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute("UPDATE mailing_list SET is_test = 2")
