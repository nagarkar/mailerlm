"""The surface rules of metalm cli.md: descriptions, examples, help, parity, boards, exit codes."""

import json
import subprocess
from pathlib import Path

from corpuslm import clikit

from mailerlm import api, cli

ROOT = Path(__file__).resolve().parent.parent


def leaves(parser):
    return [verb for verb, _ in clikit.verb_summaries(parser)]


def leaf_parsers(parser, node=None):
    node = node or parser
    action = clikit.subparsers(node)
    if action is None:
        return [node]
    return [leaf for sub in action.choices.values() for leaf in leaf_parsers(parser, sub)]


def test_list_commands_keep_their_arguments_and_api_targets():
    parser = cli.build_parser()
    for verb, arguments, expected in [
        ("add", ["friends", "--sender-name", "Ann"], {"name": "friends", "sender_name": "Ann"}),
        ("test", ["friends", "--clear"], {"name": "friends", "clear": True}),
        ("footer", ["friends", "--hide"], {"name": "friends", "show": False}),
        ("confirm", ["friends", "--reason", "known"], {"list_name": "friends", "reason": "known"}),
        ("show", [], {}),
    ]:
        parsed = vars(parser.parse_args(["lists", verb, *arguments]))
        assert parsed["api"] == f"lists_{verb}"
        assert {key: parsed[key] for key in expected} == expected
        if verb != "show":
            assert parsed["dry_run"] is False


def test_campaign_commands_keep_their_arguments_and_api_targets():
    parser = cli.build_parser()
    for verb, arguments, target, expected in [
        ("new", ["news"], "campaigns_create", {"starter": "update", "dry_run": False}),
        (
            "new",
            ["news", "--starter", "launch", "--dry-run"],
            "campaigns_create",
            {"starter": "launch", "dry_run": True},
        ),
        ("list", [], "campaigns_list", {}),
        ("check", ["news"], "campaigns_check", {}),
        (
            "preview",
            ["news"],
            "campaigns_preview",
            {"first_name": "Friend", "preferred_name": None, "list_name": None},
        ),
        (
            "preview",
            ["news", "--first-name", "Ada", "--preferred-name", "Countess", "--list", "friends"],
            "campaigns_preview",
            {"first_name": "Ada", "preferred_name": "Countess", "list_name": "friends"},
        ),
    ]:
        parsed = vars(parser.parse_args(["campaigns", verb, *arguments]))
        assert parsed["api"] == target
        assert {key: parsed[key] for key in expected} == expected
        if verb != "list":
            assert parsed["name"] == "news"


def test_every_leaf_has_a_description_and_an_example():
    for leaf in leaf_parsers(cli.build_parser()):
        assert leaf.description and "example:" in (leaf.epilog or ""), leaf.prog


def test_help_lists_every_leaf(capsys):
    assert cli.main(["help"]) == 0
    out = capsys.readouterr().out
    for verb in leaves(cli.build_parser()):
        assert verb in out


def test_every_leaf_resolves_to_an_api_function_or_a_surface_verb():
    surface = {"help", "completion", "serve"}
    for leaf in leaf_parsers(cli.build_parser()):
        name = leaf.get_default("api")
        assert name in surface or callable(getattr(api, name)), leaf.prog


def test_import_source_read_errors_return_one_with_an_actionable_message(tmp_path, capsys):
    for source in (tmp_path / "missing.csv", tmp_path):
        assert cli.main(["contacts", "import", str(source)]) == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "error: cannot read import source" in captured.err
        assert str(source) in captured.err
        assert "mailerlm help contacts import" in captured.err
        assert "Traceback" not in captured.err


def test_a_usage_error_exits_one(capsys):
    assert cli.main(["setup", "--nope"]) == 1


def test_an_unknown_verb_exits_one(capsys):
    assert cli.main(["help", "nope"]) == 1


def test_a_failing_doctor_exits_one_and_the_json_board_has_next(capsys):
    assert cli.main(["doctor", "--json"]) == 1
    board = json.loads(capsys.readouterr().out)
    assert board["next"] and board["ok"] is False


def test_completion_offers_a_subverb(capsys):
    assert cli.main(["completion", "bash"]) == 0
    assert "connect" in capsys.readouterr().out


def test_the_repo_skill_names_every_leaf():
    skill = (ROOT / ".claude" / "skills" / "mailerlm" / "SKILL.md").read_text()
    for verb in leaves(cli.build_parser()):
        assert f"mailerlm {verb}" in skill, verb


def test_the_console_script_help_runs():
    out = subprocess.run([str(ROOT / ".venv/bin/mailerlm"), "help"], capture_output=True, text=True)
    assert out.returncode == 0 and "setup" in out.stdout


def test_a_board_whose_lists_are_names_prints_without_crashing():
    text = cli.format_board({"lists": ["a", "b"], "campaign": "c"}, as_json=False)
    assert "lists: ['a', 'b']" in text


def test_list_boards_preserve_row_order_and_status_markers():
    rows = [
        {
            "name": name,
            "members": 2,
            "by_status": {"confirmed": 2},
            "test": test,
            "show_footer": footer,
        }
        for name, test, footer in [
            ("ordinary", False, True),
            ("testing", True, True),
            ("hidden", False, False),
            ("both", True, False),
        ]
    ]
    board = {"before": "start", "lists": rows, "next": "done"}
    assert cli.format_board(board, as_json=False) == "\n".join(
        [
            "before: start",
            "lists:",
            "  ordinary: 2 members {'confirmed': 2}",
            "  testing: 2 members {'confirmed': 2} [test list]",
            "  hidden: 2 members {'confirmed': 2} [footer hidden]",
            "  both: 2 members {'confirmed': 2} [test list] [footer hidden]",
            "next: done",
        ]
    )
    assert cli.format_board({"lists": []}, as_json=False) == "lists: []"


def test_per_list_send_boards_preserve_counts_and_optional_markers():
    rows = [
        {
            "list": name,
            "recipients": count,
            "footer": "shown",
            "testing_prefix": testing,
            "skipped": skipped,
            "from": "Ann <ann@example.com>",
            "subject": "News",
        }
        for name, count, testing, skipped in [
            ("friends", 1, False, 0),
            ("testing", 2, True, 3),
            ("empty", 0, False, 0),
        ]
    ]
    board = {"before": "start", "by_list": rows, "next": "done"}
    assert cli.format_board(board, as_json=False) == "\n".join(
        [
            "before: start",
            "by_list:",
            "  friends: 1 recipient, footer shown, from Ann <ann@example.com>, subject 'News'",
            "  testing: 2 recipients, footer shown, 'Testing: ' prefix, "
            "from Ann <ann@example.com>, subject 'News', skipped 3",
            "  empty: 0 recipients, footer shown, from Ann <ann@example.com>, subject 'News'",
            "next: done",
        ]
    )
    assert cli.format_board({"by_list": []}, as_json=False) == "by_list:"
    assert json.loads(cli.format_board(board, as_json=True)) == board
