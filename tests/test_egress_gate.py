# @status: green — egress gate tests
# @issues: none
# @todo: none
#
# The gate that would have blocked the previous run's headline claim. Tested against
# the exact egress that run captured from, so the regression is named, not implied.

"""US egress is required for order-sensitive capture, with no override."""

from __future__ import annotations

import pytest

from auditreel.capture.egress import (
    Egress,
    EgressBlocked,
    classify_session,
    require_us_egress,
)

US = Egress(ip="1.2.3.4", country="US", region="Florida", city="Orlando", org="AS1 Example", raw={})

# The real egress of the 2026-08-01 Example run.
BOGOTA = Egress(
    ip="187.13.11.137",
    country="CO",
    region="Bogota D.C.",
    city="Bogotá",
    org="AS212238 Datacamp Limited",
    raw={},
)


def test_us_egress_passes():
    assert require_us_egress(US) is US


def test_the_bogota_egress_that_shipped_last_time_is_blocked():
    with pytest.raises(EgressBlocked) as exc:
        require_us_egress(BOGOTA)
    assert "Bogota" in str(exc.value)
    assert "US egress" in str(exc.value)


def test_the_block_message_says_how_to_fix_it():
    """A gate that stops you without telling you what to do gets worked around."""
    with pytest.raises(EgressBlocked) as exc:
        require_us_egress(BOGOTA)
    assert "VPN" in str(exc.value)


@pytest.mark.parametrize("country", ["CO", "GB", "DE", "CA", "MX", ""])
def test_every_non_us_country_is_blocked(country):
    egress = Egress(ip="1.1.1.1", country=country, region="r", city="c", org="o", raw={})
    with pytest.raises(EgressBlocked):
        require_us_egress(egress)


def test_lowercase_country_code_still_counts_as_us():
    egress = Egress(ip="1.1.1.1", country="us", region="FL", city="Orlando", org="o", raw={})
    assert require_us_egress(egress).is_us


def test_signed_out_on_us_egress_is_the_only_full_session_class():
    assert classify_session(signed_out=True, egress=US) == "signed_out_us"


def test_signed_in_downgrades_the_session_even_on_us_egress():
    assert classify_session(signed_out=False, egress=US) == "signed_in_fallback"


def test_signed_out_from_the_wrong_country_still_downgrades():
    """Signing out does not undo geography."""
    assert classify_session(signed_out=True, egress=BOGOTA) == "signed_in_fallback"


def test_there_is_no_override_parameter():
    """An override would be used exactly once, on the run that mattered."""
    import inspect

    params = set(inspect.signature(require_us_egress).parameters)
    assert params == {"egress"}, f"unexpected parameters: {params}"
