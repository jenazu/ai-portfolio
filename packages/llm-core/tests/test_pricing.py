import pytest

from llm_core import PriceTable, UnknownModelError, Usage


@pytest.fixture(scope="module")
def prices() -> PriceTable:
    return PriceTable.load()


def test_bundled_table_has_default_models(prices):
    assert {"claude-haiku-5-5", "claude-sonnet-5-5"} <= set(prices.models)


def test_haiku_short_prompt_cost(prices):
    usage = Usage(input_tokens=10_000, output_tokens=2_000)
    expected = (10_000 * 0.10 + 2_000 * 0.50) / 1_000_000
    assert prices.cost("claude-haiku-5-5", usage) == pytest.approx(expected)


def test_haiku_long_prompt_uses_higher_rates_for_whole_request(prices):
    # 90k uncached + 20k cache read = 110k prompt tokens, over the 100k threshold.
    usage = Usage(input_tokens=90_000, cache_read_tokens=20_000, output_tokens=1_000)
    expected = (90_000 * 0.50 + 20_000 * 0.05 + 1_000 * 2.50) / 1_000_000
    assert prices.cost("claude-haiku-5-5", usage) == pytest.approx(expected)


def test_threshold_is_exclusive(prices):
    usage = Usage(input_tokens=100_000)
    assert prices.cost("claude-haiku-5-5", usage) == pytest.approx(100_000 * 0.10 / 1_000_000)


def test_sonnet_cache_categories(prices):
    usage = Usage(
        input_tokens=1_000,
        output_tokens=500,
        cache_write_5m_tokens=2_000,
        cache_write_1h_tokens=3_000,
        cache_read_tokens=4_000,
    )
    expected = (1_000 * 2 + 500 * 10 + 2_000 * 2.5 + 3_000 * 4 + 4_000 * 0.10) / 1_000_000
    assert prices.cost("claude-sonnet-5-5", usage) == pytest.approx(expected)


def test_unknown_model_raises(prices):
    with pytest.raises(UnknownModelError):
        prices.cost("gpt-unknown", Usage(input_tokens=1))


def test_load_custom_file(tmp_path):
    path = tmp_path / "p.toml"
    path.write_text(
        'verified = "x"\n[models.m]\ninput = 1\noutput = 2\n'
        "cache_write_5m = 0\ncache_write_1h = 0\ncache_read = 0\n",
        encoding="utf-8",
    )
    table = PriceTable.load(path)
    assert table.cost("m", Usage(input_tokens=1_000_000, output_tokens=1_000_000)) == 3
