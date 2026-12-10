import pytest

from livingpaper.application.analysis_options import AnalysisOptions, AnalysisOptionsError, read_analysis_options


def test_with_nothing_set_the_defaults_are_kept() -> None:
    assert read_analysis_options({}) == AnalysisOptions()
    assert read_analysis_options({"ANALYSIS_PAGES_PER_PART": "  "}) == AnalysisOptions()


def test_the_pages_per_part_and_the_parallel_calls_come_from_the_environment() -> None:
    options = read_analysis_options({"ANALYSIS_PAGES_PER_PART": " 10 ", "ANALYSIS_PARALLEL_CALLS": "1"})

    assert (options.pages_per_part, options.max_parallel_calls) == (10, 1)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ANALYSIS_PAGES_PER_PART", "0"),
        ("ANALYSIS_PAGES_PER_PART", "1001"),
        ("ANALYSIS_PAGES_PER_PART", "ten"),
        ("ANALYSIS_PAGES_PER_PART", "-3"),
        ("ANALYSIS_PARALLEL_CALLS", "21"),
        ("ANALYSIS_PARALLEL_CALLS", "٣"),
    ],
)
def test_a_value_that_cannot_be_used_stops_the_start_naming_the_variable(name: str, value: str) -> None:
    with pytest.raises(AnalysisOptionsError, match=name):
        read_analysis_options({name: value})
