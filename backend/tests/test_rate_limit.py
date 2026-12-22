from app.core import rate_limit


def test_limit_applies_per_address_and_resets_after_a_minute():
    rate_limit.reset()
    assert all(rate_limit.allow("1.1.1.1", "auth", 3, 100.0) for _ in range(3))
    assert not rate_limit.allow("1.1.1.1", "auth", 3, 101.0)
    assert rate_limit.allow("2.2.2.2", "auth", 3, 101.0)
    assert rate_limit.allow("1.1.1.1", "auth", 3, 161.0)
    rate_limit.reset()
