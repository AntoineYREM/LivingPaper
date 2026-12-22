"""PAPER-148: only seriously harmful moderation categories block a conversation."""

from livingpaper.application.moderation import BLOCKING_CATEGORIES, blocks, flagged_blocking


def test_the_blocking_categories_are_the_openai_names_of_the_kill_switch() -> None:
    assert (
        frozenset(
            {
                "self-harm",
                "self-harm/intent",
                "self-harm/instructions",
                "sexual/minors",
                "harassment/threatening",
                "hate/threatening",
            }
        )
        == BLOCKING_CATEGORIES
    )


def test_self_harm_and_its_subcategories_block() -> None:
    assert blocks({"self-harm": True})
    assert blocks({"self-harm/intent": True})
    assert blocks({"self-harm/instructions": True})


def test_sexual_content_involving_minors_blocks() -> None:
    assert blocks({"sexual/minors": True})


def test_threatening_hate_or_harassment_blocks() -> None:
    assert blocks({"harassment/threatening": True})
    assert blocks({"hate/threatening": True})


def test_other_flags_do_not_block() -> None:
    assert not blocks({"sexual": True, "violence": True, "violence/graphic": True, "hate": True, "harassment": True})
    assert not blocks({"illicit": True, "illicit/violent": True})
    assert not blocks({})


def test_flagged_blocking_lists_only_the_blocking_names() -> None:
    flagged = flagged_blocking(
        {
            "self-harm": True,
            "sexual": True,
            "sexual/minors": False,
            "hate/threatening": True,
            "violence": True,
        }
    )

    assert flagged == ("hate/threatening", "self-harm")
