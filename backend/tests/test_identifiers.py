"""Tests for `rtb.identifiers` and the creation gate that applies it.

A campaign id is chosen by a human, never generated, and is write-once
with no rename path anywhere in `rtb.storage`. So the creation gate is
not merely the best place to catch a bad name -- it is the ONLY place,
and a rule that lives in a document instead of in code catches nothing.
That is what this file exists to prevent: the first attempt at this
shipped the convention as prose in `CLAUDE.md` and changed no behaviour.

The two halves are tested apart on purpose. `validate_identifier` owns
the SHAPE; `CampaignCreateRequest` owns WHERE the shape is enforced. A
test that only exercised the validator would pass with the field
validator deleted.
"""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from rtb.api.models import CampaignCreateRequest
from rtb.identifiers import (
    IDENTIFIER_PATTERN,
    InvalidIdentifierError,
    mint_identifier,
    validate_identifier,
)

GOOD = "20260804-eurusd-d1-rsi2-connors-001"


class TestTheShape:
    def test_the_documented_example_is_accepted(self) -> None:
        # The literal id `CLAUDE.md` and the form's help text both show.
        # A rule whose own example fails is worse than no rule.
        assert validate_identifier(GOOD) == GOOD

    def test_the_value_is_returned_unchanged(self) -> None:
        # Returned rather than validated-in-place so a caller cannot use
        # the function and forget its result, and so it drops into a
        # Pydantic field validator without restating the field name.
        assert validate_identifier(GOOD) is GOOD

    @pytest.mark.parametrize(
        "campaign_id",
        [
            "eurusd-d1-rsi2-connors-001",  # no prefix at all -- the whole point
            "2026-08-04-eurusd-d1",  # hyphenated date does not sort as one token
            "260804-eurusd-d1",  # two-digit year
            "202608041-eurusd",  # nine digits
            "20260804",  # prefix and nothing else
            "20260804-",  # trailing hyphen, empty segment
            "-20260804-eurusd",  # leading hyphen
            "20260804--eurusd",  # empty inner segment
            "",
        ],
    )
    def test_a_name_without_the_sortable_shape_is_refused(
        self, campaign_id: str
    ) -> None:
        with pytest.raises(InvalidIdentifierError):
            validate_identifier(campaign_id)

    def test_uppercase_is_refused_rather_than_lowercased(self) -> None:
        # NOT normalised. The id is a write-once primary identity the
        # operator reads back in a directory name, a URL and a database
        # row; storing something other than what was typed is how two
        # people name one campaign two ways. Lowercase is required
        # because the directory lands on a case-insensitive Windows path
        # while the URL comparison that serves it is case-sensitive.
        with pytest.raises(InvalidIdentifierError):
            validate_identifier("20260804-EURUSD-d1")

    def test_a_non_ascii_letter_is_refused(self) -> None:
        # THE DEAD-LINK TRAP, closed at the gate. `RunIdentity.slug`
        # sanitises with `str.isalnum()`, which is Unicode-aware, so an
        # accented id survives into the report directory name unchanged;
        # THE MISMATCH THIS ONCE GUARDED AGAINST IS NOW CLOSED (see the
        # next test): `slug` sanitises against the same
        # `rtb.reports_root.is_servable_segment` the serve route applies,
        # so an accented id no longer yields a listed-then-404 link.
        #
        # This refusal SURVIVES that fix for a different reason: the
        # sanitiser REWRITES, so `señal` becomes `se-al`. Servable, and
        # no longer the id the operator chose -- two ids differing only
        # in accents would land in one directory. Refusing at creation
        # keeps the identifier and its directory the same string.
        with pytest.raises(InvalidIdentifierError):
            validate_identifier("20260804-eurusd-d1-señal-001")

    def test_the_trap_this_refusal_prevents_is_real(self) -> None:
        # UPDATED, not deleted, and what decided it: the underlying
        # mismatch this pinned is now CLOSED. `RunIdentity.slug` no longer
        # passes an accent through -- it sanitises against the SAME
        # `rtb.reports_root.is_servable_segment` the serve route applies,
        # so the writer can no longer mint a directory the reader refuses.
        # The old form asserted `slug == accented` and imported a private
        # `_SAFE_SEGMENT` that no longer exists, because there is now one
        # rule rather than two that disagreed.
        #
        # THE REFUSAL ABOVE IS STILL RIGHT, for a reason that survived the
        # fix: what `slug` does with an accent is REWRITE it, so `señal`
        # becomes `se-al`. Servable, and no longer the id the operator
        # chose -- two ids differing only in accents would land in one
        # directory. Refusing at the creation surface keeps the
        # identifier and its directory the same string, which is the
        # whole reason the convention exists.
        from rtb.reporting.models import RunIdentity
        from rtb.reports_root import is_servable_segment

        accented = "20260804-eurusd-d1-señal-001"
        slug = RunIdentity(campaign_id=accented).slug
        assert is_servable_segment(slug), "no longer listed-then-404: the link works"
        assert slug != accented, "and the cost is that the id was rewritten"
        assert slug == "20260804-eurusd-d1-se-al-001"

    @pytest.mark.parametrize("campaign_id", ["20261332-eurusd", "20260230-eurusd"])
    def test_eight_digits_that_are_not_a_date_are_refused(
        self, campaign_id: str
    ) -> None:
        # `20261332` matches the pattern and is not a day. A prefix that
        # is not a date sorts somewhere meaningless, and sorting is the
        # only thing the prefix is for. 20260230 is the leap-year-shaped
        # case the pattern alone cannot see.
        with pytest.raises(InvalidIdentifierError):
            validate_identifier(campaign_id)

    def test_a_real_leap_day_is_accepted(self) -> None:
        # The other side of the check above: refusing 2024-02-29 would be
        # an outage on a legitimate date.
        assert validate_identifier("20240229-eurusd-d1") == "20240229-eurusd-d1"

    def test_an_implausible_year_is_refused(self) -> None:
        with pytest.raises(InvalidIdentifierError):
            validate_identifier("10260804-eurusd-d1")

    def test_a_trailing_newline_is_refused(self) -> None:
        # `fullmatch`, never an anchored `match`: `$` also matches BEFORE
        # a final newline, which is how an id ending in "\n" slips
        # through a pattern that plainly means to exclude it.
        with pytest.raises(InvalidIdentifierError):
            validate_identifier(f"{GOOD}\n")

    def test_the_pattern_is_narrower_than_the_serve_gate(self) -> None:
        # `_SAFE_SEGMENT` also admits `.` and uppercase. That is correct
        # for a reader, which must tolerate whatever is already on disk,
        # and wrong for a creation gate, which decides what may exist.
        assert IDENTIFIER_PATTERN.fullmatch("20260804-a.b") is None


class TestTheMinter:
    def test_it_stamps_the_date_it_is_given(self) -> None:
        assert (
            mint_identifier("eurusd-d1-rsi2-connors-001", on=date(2026, 8, 4))
            == GOOD
        )

    def test_what_it_mints_always_passes_the_gate(self) -> None:
        # A helper that produced output the creation gate then refused
        # would be worse than no helper, so it validates before
        # returning. Pinned rather than assumed.
        minted = mint_identifier("eurusd-d1-idea-001", on=date(2026, 1, 9))
        assert validate_identifier(minted) == minted
        assert minted.startswith("20260109-")

    def test_it_refuses_to_mint_from_an_unusable_name(self) -> None:
        with pytest.raises(InvalidIdentifierError):
            mint_identifier("EURUSD D1", on=date(2026, 8, 4))

    def test_it_defaults_to_today(self) -> None:
        minted = mint_identifier("eurusd-d1")
        assert minted.startswith(date.today().strftime("%Y%m%d-"))


class TestTheCreationGate:
    """WHERE the rule is enforced, which is a separate fact from what it
    says. Every one of these would still pass with `validate_identifier`
    perfect and the field validator deleted -- except that they assert
    against `CampaignCreateRequest` itself.
    """

    def _body(self, campaign_id: str) -> dict[str, object]:
        """The API's own valid body, with only the id swapped.

        REUSED from `test_api_campaign_create`, never hand-rolled here.
        A first draft wrote its own body and got the robustness sections
        wrong, so the "invalid id is refused" test passed on a
        `ValidationError` about missing `perturbations` -- it would have
        stayed green with the id rule deleted. A shared body makes the id
        the ONLY thing that varies, which is the whole claim.
        """
        from tests.test_api_campaign_create import _BODY

        return {**_BODY, "campaign_id": campaign_id}

    def test_a_date_first_id_is_admitted(self) -> None:
        request = CampaignCreateRequest.model_validate(self._body(GOOD))
        assert request.campaign_id == GOOD

    def test_an_unprefixed_id_is_refused_by_the_request_model(self) -> None:
        # The shape that every campaign on this machine before 2026-08-04
        # carries. Refused at creation only -- nothing reads existing rows
        # back through this model, so no stored campaign becomes invalid.
        with pytest.raises(ValidationError):
            CampaignCreateRequest.model_validate(
                self._body("eurusd-d1-rsi2-connors-001")
            )

    def test_the_repository_still_accepts_anything(self) -> None:
        # NOT enforced there, deliberately. Every campaign in every
        # existing test names itself `camp-001`, and a refusal that fires
        # on inputs that were correct for their purpose is an outage
        # rather than a guard -- this project's `over-strict is a
        # regression` rule. Pinned so the asymmetry is a decision rather
        # than an oversight someone later "fixes".
        import inspect

        from rtb.storage import campaigns

        source = inspect.getsource(campaigns.CampaignRepository.create)
        # The LIVE symbol name. An earlier revision asserted against
        # `validate_campaign_id`, which the rename to `rtb.identifiers`
        # deleted -- so the assertion could never fail again and pinned
        # nothing at all. A decision pin that survives a rename by
        # becoming vacuous is worse than no pin.
        assert "validate_identifier" not in source
