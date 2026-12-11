"""What the commands share, and the outputs that must stay those of the .NET tool: the numbers, the page of compare (two pages
written by the .NET tool are kept in golden/) and the six charts of docs/images/evals (drawn again from the published runs)."""

import io
import json
from pathlib import Path

import pytest

from livingpaper.evals.charts import run_charts
from livingpaper.evals.compare import run_compare
from livingpaper.evals.files import EvalError, added, data_folder, fixed, locate_run, plain, signed
from livingpaper.evals.options import ChartsOptions, CompareOptions

REPOSITORY = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "golden"


# ---- Numbers, as the .NET tool wrote them (measured with .NET 10) ----


@pytest.mark.parametrize(
    ("value", "f2", "custom", "custom3", "sign"),
    [
        (2.675, "2.67", "2.68", "2.675", "+2.68"),
        (1.005, "1.00", "1.01", "1.005", "+1.01"),
        (0.125, "0.12", "0.13", "0.125", "+0.13"),
        (2.5, "2.50", "2.5", "2.5", "+2.50"),
        (0.0045, "0.00", "0", "0.005", "0.00"),
        (4.345, "4.34", "4.35", "4.345", "+4.35"),
        (-0.001, "-0.00", "-0", "-0.001", "0.00"),
        (-0.005, "-0.01", "-0.01", "-0.005", "-0.01"),
        (200 / 3, "66.67", "66.67", "66.667", "+66.67"),
    ],
)
def test_numbers_are_written_as_dotnet_wrote_them(value: float, f2: str, custom: str, custom3: str, sign: str) -> None:
    assert fixed(value, 2) == f2
    assert plain(value) == custom
    assert plain(value, 3) == custom3
    assert signed(value) == sign


def test_numbers_are_added_one_after_the_other_as_dotnet_adds_them() -> None:
    means = [4.0, 3.0, 10 / 3, 13 / 3, 14 / 3, 14 / 3, 14 / 3, 13 / 3]

    assert added(means) / len(means) == 4.125000000000001
    assert fixed(added(means) / len(means), 2) == "4.13"


# ---- Folders ----


def test_a_run_is_found_by_its_path_or_by_its_id_in_the_folders(tmp_path: Path) -> None:
    runs, published = tmp_path / "runs", tmp_path / "published"
    runs.mkdir()
    published.mkdir()
    (published / "r1.json").write_text("{}", encoding="utf-8")

    assert locate_run("r1", [runs, published]) == published / "r1.json"
    assert locate_run("r1.json", [runs, published]) == published / "r1.json"
    assert locate_run(str(published / "r1.json"), [runs]) == published / "r1.json"


@pytest.mark.parametrize("name", ["../secret", "a/b", "a\\b", "missing"])
def test_a_run_id_never_leads_out_of_the_folders(tmp_path: Path, name: str) -> None:
    with pytest.raises(EvalError):
        locate_run(name, [tmp_path])


def test_the_data_folder_is_the_one_set_then_the_local_one_with_settings_then_the_one_of_the_site(tmp_path: Path) -> None:
    site = tmp_path / "repo" / "backend" / "data"
    site.mkdir(parents=True)
    (site / "settings.json").write_text("{}", encoding="utf-8")
    below = tmp_path / "repo" / "evals"
    below.mkdir()

    assert data_folder(str(tmp_path / "chosen"), below) == (tmp_path / "chosen").resolve()
    assert data_folder(None, below) == site
    (below / "data").mkdir()
    (below / "data" / "settings.json").write_text("{}", encoding="utf-8")
    assert data_folder(" ", below) == below / "data"
    assert data_folder(None, tmp_path) == tmp_path / "data"


# ---- The outputs of the .NET tool ----


@pytest.mark.parametrize(
    ("golden", "a", "b"),
    [
        (
            "compare-deepseek-opus.txt",
            "20261123-191324-deepseek-deepseek-v4-1-flash",
            "20261123-214143-anthropic-claude-opus-5-5",
        ),
        ("compare-gemma-gemma.txt", "20261123-201504-gemma3-4b", "20261123-230152-gemma3-4b"),
    ],
)
def test_compare_writes_the_page_the_dotnet_tool_wrote(golden: str, a: str, b: str) -> None:
    published = REPOSITORY / "evals" / "published"
    out = io.StringIO()

    code = run_compare(CompareOptions(False, str(published / f"{a}.json"), str(published / f"{b}.json")), out)

    assert code == 0
    assert out.getvalue() == (GOLDEN / golden).read_text(encoding="utf-8")


def test_charts_draws_the_pictures_of_the_repository_again_byte_for_byte(tmp_path: Path) -> None:
    out = io.StringIO()

    code = run_charts(ChartsOptions(False, str(tmp_path)), out)

    assert code == 0
    drawn = sorted(path.name for path in tmp_path.glob("*.svg"))
    assert drawn == sorted(f"{chart}-{theme}.svg" for chart in ("quality", "value", "latency") for theme in ("light", "dark"))
    for name in drawn:
        assert (tmp_path / name).read_bytes() == (REPOSITORY / "docs" / "images" / "evals" / name).read_bytes(), name


def test_the_published_runs_are_all_read(tmp_path: Path) -> None:
    from livingpaper.evals.records import load_run, run_to_json

    for path in sorted((REPOSITORY / "evals" / "published").glob("*.json")):
        if path.name == "latency.json":
            continue
        record = load_run(path)
        again = tmp_path / path.name
        again.write_text(run_to_json(record), encoding="utf-8")
        assert load_run(again) == record
        written = json.loads(run_to_json(record))
        original = json.loads(path.read_text(encoding="utf-8"))
        assert [result["reply"] for result in written["results"]] == [result["reply"] for result in original["results"]]
