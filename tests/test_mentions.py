import pytest

from tackdown.mentions import find_mentions, near_misses

NAMES = ["user", "claude", "alpha", "beta"]


def test_finds_known_names_case_insensitively_in_order():
    assert find_mentions("@Alpha see this, (@user) and @alpha again", NAMES) == ["alpha", "user"]


@pytest.mark.parametrize("text", ["mail me at a@user.com", "use `@alpha` here",
                                  "```\n@alpha\n```", "x@alpha", "@dataclass", "@types/node"])
def test_not_mentions(text):
    assert find_mentions(text, NAMES) == []


def test_near_miss_suggests_closest_name():
    assert near_misses("ping @alpah and @betta", NAMES) == [("alpah", "alpha"), ("betta", "beta")]


@pytest.mark.parametrize("text", ["@dataclass", "@alpha", "@ab", "`@alpah`"])
def test_no_near_miss(text):
    assert near_misses(text, NAMES) == []


@pytest.mark.parametrize("text", ["[@user]", "{@user}", "@user\n", "see\n@user", "@user.", "@user, ok", "@user.\nnext"])
def test_mention_positions(text):
    assert find_mentions(text, NAMES) == ["user"]


def test_followed_by_dot_letter_is_not_a_mention():
    assert find_mentions("@user.name", NAMES) == []


def test_mention_after_code_block_and_span():
    text = "```py\n@user\n```\n@claude and `@user` and @beta"
    assert find_mentions(text, NAMES) == ["claude", "beta"]


def test_tilde_fence_and_unclosed_fence():
    assert find_mentions("~~~\n@user\n~~~\n@claude", NAMES) == ["claude"]
    assert find_mentions("@claude\n```\n@user", NAMES) == ["claude"]


def test_returns_name_as_listed():
    assert find_mentions("@ALPHA", ["Alpha"]) == ["Alpha"]


def test_near_miss_ties_resolved_by_name_order():
    assert near_misses("@abcd", ["abce", "abcf"]) == [("abcd", "abce")]
    assert near_misses("@abcd", ["abcf", "abce"]) == [("abcd", "abcf")]


def test_near_miss_picks_closest():
    assert near_misses("@alphaa", ["alp", "alpha"]) == [("alphaa", "alpha")]


def test_near_miss_distance_limit():
    assert near_misses("@alp", NAMES) == []
    assert near_misses("@alphaxx", NAMES) == [("alphaxx", "alpha")]
    assert near_misses("@alphaxxx", NAMES) == []


def test_near_miss_case_insensitive_exact_is_not_miss():
    assert near_misses("@ALPHA @Alpah", NAMES) == [("Alpah", "alpha")]


def test_candidate_followed_by_dot_or_slash_is_rejected_not_truncated():
    assert near_misses("@alpha.io", NAMES) == []
    assert near_misses("@beta.foo and @alpha.io", NAMES) == []
    assert near_misses("@beta/x", NAMES) == []
    assert find_mentions("@users.x", ["user"]) == []


def test_sentence_ending_full_stop_still_counts():
    assert find_mentions("@alpha. Done", NAMES) == ["alpha"]
