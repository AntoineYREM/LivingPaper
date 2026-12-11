"""The `charts` command (ChartData, ChartSvg and ChartsCommand in .NET): reads the files kept in the repository (nothing is sent
anywhere, Langfuse is not needed), works out the figures, and writes the six pictures of evals/README.md. Nothing is typed in by hand:
a figure on a chart is the one of the files. The SVG text is the one the .NET tool wrote, byte for byte."""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO
from xml.sax.saxutils import escape

from livingpaper.application.prompts import PromptFileError
from livingpaper.evals.files import EvalError, added, find_in_repository, fixed, plain
from livingpaper.evals.latency import LatencyEntry, read_latency_file
from livingpaper.evals.options import ChartsOptions
from livingpaper.evals.prices import PriceList, read_prices
from livingpaper.evals.records import RunRecord, load_run
from livingpaper.persistence.prompt_file import FilePromptProvider


@dataclass(frozen=True)
class QualityRow:
    """The average grade of a model with the first prompt and with the current one."""

    label: str
    before: float
    after: float


@dataclass(frozen=True)
class ValuePoint:
    """The average grade of a model with the current prompt and what 1,000 replies of its chat cost (None when the model has no
    price, 0 for a free or local model)."""

    name: str
    score: float
    cost_per_1000: float | None

    @property
    def is_free(self) -> bool:
        return self.cost_per_1000 == 0


@dataclass(frozen=True)
class LatencyBar:
    name: str
    total_seconds: float
    first_text_seconds: float | None


@dataclass(frozen=True)
class ChartData:
    quality: list[QualityRow]
    value: list[ValuePoint]
    latency: list[LatencyBar]
    currency: str
    notes: list[str]


def _mean_grade(runs: Sequence[RunRecord]) -> float | None:
    """The mean of the grades of every graded answer of the runs (an answer the judge could not grade is left out)."""
    grades = [result.score for run in runs for result in run.results if result.score is not None]
    return sum(grades) / len(grades) if grades else None


def build_chart_data(
    runs: Sequence[RunRecord], latencies: Sequence[LatencyEntry], prices: PriceList, baseline_hash: str, current_hash: str
) -> ChartData:
    """The main dataset is the one on which the most models were run with the current prompt (Emma Bovary): the charts of the price
    and of the time are about it, and the chart "before and after" adds the rows of the other datasets, named after their
    character."""
    models_by_dataset: dict[str, set[str]] = {}
    for run in runs:
        if run.prompts_hash == current_hash:
            models_by_dataset.setdefault(run.dataset, set()).add(run.chat.model)
    if not models_by_dataset:
        return ChartData([], [], [], prices.currency, ["No published run was made with the current chat prompt."])
    main = sorted(models_by_dataset, key=lambda dataset: (-len(models_by_dataset[dataset]), dataset))[0]
    notes: list[str] = []
    return ChartData(
        _quality_rows(runs, prices, baseline_hash, current_hash, main),
        _value_points(runs, prices, current_hash, main, notes),
        _latency_bars(latencies, prices, main),
        prices.currency,
        notes,
    )


def _grouped[K](runs: Sequence[RunRecord], key: Callable[[RunRecord], K]) -> dict[K, list[RunRecord]]:
    groups: dict[K, list[RunRecord]] = {}
    for run in runs:
        groups.setdefault(key(run), []).append(run)
    return groups


def _quality_rows(runs: Sequence[RunRecord], prices: PriceList, baseline: str, current: str, main: str) -> list[QualityRow]:
    rows: list[tuple[str, QualityRow]] = []
    for (dataset, model), group in _grouped(runs, lambda run: (run.dataset, run.chat.model)).items():
        before = _mean_grade([run for run in group if run.prompts_hash == baseline])
        after = _mean_grade([run for run in group if run.prompts_hash == current])
        if before is None or after is None:
            continue
        name = prices.name_of(model)
        words = group[0].character.split()
        label = name if dataset == main else f"{name} · {words[0] if words else group[0].character}"
        rows.append((dataset, QualityRow(label, before, after)))
    rows.sort(key=lambda row: (0 if row[0] == main else 1, -row[1].after, row[1].label))
    return [row for _, row in rows]


def _value_points(runs: Sequence[RunRecord], prices: PriceList, current: str, main: str, notes: list[str]) -> list[ValuePoint]:
    points: list[ValuePoint] = []
    chosen = [run for run in runs if run.prompts_hash == current and run.dataset == main]
    for model, group in _grouped(chosen, lambda run: run.chat.model).items():
        score = _mean_grade(group)
        if score is None:
            continue
        costs = [prices.cost_of(run.chat.model, run.tokens.chat) for run in group]
        per_1000: float | None = None
        if all(cost is not None for cost in costs):
            per_1000 = added(cost or 0.0 for cost in costs) / sum(len(run.results) for run in group) * 1000
        else:
            notes.append(f"{model} has no price in the price file: it is left out of the chart of the price.")
        points.append(ValuePoint(prices.name_of(model), score, per_1000))
    return sorted(points, key=lambda point: point.name)


def _latency_bars(latencies: Sequence[LatencyEntry], prices: PriceList, main: str) -> list[LatencyBar]:
    latest: dict[str, LatencyEntry] = {}
    for entry in latencies:
        # The latest run of each model.
        if entry.dataset == main and (entry.model not in latest or entry.run_id > latest[entry.model].run_id):
            latest[entry.model] = entry
    ordered = sorted(latest.values(), key=lambda entry: (entry.mean_seconds, entry.model))
    return [LatencyBar(prices.name_of(entry.model), entry.mean_seconds, entry.first_text_seconds) for entry in ordered]


# ---- The pictures ----


@dataclass(frozen=True)
class ChartTheme:
    """The colors of a chart for one theme. The blue and the orange are the first two colors of the project's palette for charts
    (checked for color-blind readers and contrast in the light and in the dark mode); strong and soft are two steps of the blue, for
    a bar that has two parts; gray is for what is "before". The surface is part of the picture, so it reads on any page."""

    name: str
    surface: str
    ink: str
    ink_secondary: str
    grid: str
    blue: str
    orange: str
    gray: str
    strong: str
    soft: str


LIGHT = ChartTheme("light", "#fcfcfb", "#0b0b0b", "#52514e", "#e3e2de", "#2a78d6", "#eb6834", "#8e8d87", "#184f95", "#6da7ec")
DARK = ChartTheme("dark", "#1a1a19", "#f0efec", "#c3c2b7", "#343432", "#3987e5", "#d95926", "#9b9a93", "#86b6ef", "#256abf")

_WIDTH = 720
_FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"


def _escape(text: str) -> str:
    # SecurityElement.Escape of .NET: the five characters of XML.
    return escape(text, {'"': "&quot;", "'": "&apos;"})


def _number(value: float) -> str:
    """A grade or a time with two decimals, written as the reports of the tool write them, so the pictures and the tables agree."""
    return fixed(value, 2)


def _money(value: float) -> str:
    return plain(value, 2) if value >= 1 else plain(value, 3)


def _coordinate(value: float) -> str:
    return plain(value, 2)


def _one_decimal(value: float) -> str:
    """value.ToString("0.0") of .NET."""
    text = plain(value, 1)
    return text if "." in text else text + ".0"


class _Svg:
    def __init__(self, height: int, title: str, description: str, theme: ChartTheme) -> None:
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_WIDTH} {height}" width="{_WIDTH}" height="{height}" role="img" '
            f'aria-labelledby="title desc" font-family="{_FONT}">\n',
            f'  <title id="title">{_escape(title)}</title>\n',
            f'  <desc id="desc">{_escape(description)}</desc>\n',
            f'  <rect width="{_WIDTH}" height="{height}" rx="10" fill="{theme.surface}"/>\n',
        ]

    def text(
        self,
        x: float,
        y: float,
        text: str,
        size: int,
        fill: str,
        anchor: str = "start",
        weight: str | None = None,
        rotate: int = 0,
    ) -> None:
        part = f'  <text x="{_coordinate(x)}" y="{_coordinate(y)}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"'
        if weight is not None:
            part += f' font-weight="{weight}"'
        if rotate != 0:
            part += f' transform="rotate({rotate} {_coordinate(x)} {_coordinate(y)})"'
        self.parts.append(part + ">" + _escape(text) + "</text>\n")

    def line(self, x1: float, y1: float, x2: float, y2: float, stroke: str, width: int, dash: str | None = None) -> None:
        dashes = "" if dash is None else f' stroke-dasharray="{dash}"'
        self.parts.append(
            f'  <line x1="{_coordinate(x1)}" y1="{_coordinate(y1)}" x2="{_coordinate(x2)}" y2="{_coordinate(y2)}" stroke="{stroke}" '
            f'stroke-width="{width}"{dashes}/>\n'
        )

    def dot(self, x: float, y: float, fill: str, ring: str) -> None:
        """A dot with a ring of the color of the surface, so that two dots that touch stay apart."""
        self.parts.append(
            f'  <circle cx="{_coordinate(x)}" cy="{_coordinate(y)}" r="6" fill="{fill}" stroke="{ring}" stroke-width="2"/>\n'
        )

    def square(self, x: float, y: float, fill: str) -> None:
        self.parts.append(f'  <rect x="{_coordinate(x)}" y="{_coordinate(y)}" width="12" height="12" rx="2" fill="{fill}"/>\n')

    def bar(self, x: float, y: float, width: float, height: float, fill: str) -> None:
        self.parts.append(
            f'  <rect x="{_coordinate(x)}" y="{_coordinate(y)}" width="{_coordinate(max(width, 1))}" height="{_coordinate(height)}" '
            f'rx="3" fill="{fill}"/>\n'
        )

    def end(self) -> str:
        return "".join(self.parts) + "</svg>\n"


def quality_svg(rows: Sequence[QualityRow], theme: ChartTheme) -> str:
    """Before and after: one row per model, a dot for the grade with the first prompt, a dot for the current one, and a line."""
    left, right, top, row_height = 200.0, 660.0, 100.0, 44.0
    low = 3.0 if not rows else min(3.0, math.floor(min(min(row.before, row.after) for row in rows) * 2) / 2)
    high = 5.0

    def x_of(grade: float) -> float:
        return left + (min(max(grade, low), high) - low) / (high - low) * (right - left)

    bottom = top + len(rows) * row_height
    svg = _Svg(
        int(bottom) + 56,
        "Average grade before and after the change of prompt",
        "; ".join(f"{row.label}: {_number(row.before)} before, {_number(row.after)} after" for row in rows),
        theme,
    )
    svg.text(24, 32, "Average grade before and after the change of prompt", 17, theme.ink, weight="600")
    subtitle = f"Grade from 1 to 5 given by the judge, mean of the answers. The axis starts at {plain(low)}."
    svg.text(24, 54, subtitle, 12, theme.ink_secondary)
    svg.dot(28, 78, theme.gray, theme.surface)
    svg.text(40, 82, "with the first prompt", 12, theme.ink_secondary)
    svg.dot(190, 78, theme.blue, theme.surface)
    svg.text(202, 82, "with the improved prompt", 12, theme.ink_secondary)

    grade = low
    while grade <= high + 0.001:
        svg.line(x_of(grade), top - 4, x_of(grade), bottom, theme.grid, 1)
        svg.text(x_of(grade), bottom + 20, _one_decimal(grade), 11, theme.ink_secondary, "middle")
        grade += 0.5

    for index, row in enumerate(rows):
        y = top + index * row_height + row_height / 2
        svg.text(left - 14, y + 4, row.label, 13, theme.ink, "end")
        svg.line(x_of(row.before), y, x_of(row.after), y, theme.gray, 2)
        svg.dot(x_of(row.before), y, theme.gray, theme.surface)
        svg.dot(x_of(row.after), y, theme.blue, theme.surface)
        higher = row.after >= row.before
        svg.text(
            x_of(row.before) + (-12 if higher else 12), y + 4, _number(row.before), 12, theme.ink, "end" if higher else "start"
        )
        svg.text(
            x_of(row.after) + (12 if higher else -12),
            y + 4,
            _number(row.after),
            12,
            theme.ink,
            "start" if higher else "end",
            "600",
        )
    return svg.end()


def value_svg(points: Sequence[ValuePoint], currency: str, theme: ChartTheme) -> str:
    """Grade and price: one dot per model. Free and local models have no price to put on a logarithmic axis, so they stand in a band
    of their own."""
    plot_left, band_x, separator_x, axis_left, axis_right, top, bottom = 56.0, 84.0, 250.0, 270.0, 690.0, 104.0, 364.0
    paid = [point for point in points if point.cost_per_1000 is not None and point.cost_per_1000 > 0]
    free = [point for point in points if point.is_free]
    y_low = 1.5 if not points else min(1.5, math.floor(min(point.score for point in points) * 2) / 2)
    y_high = 5.0

    def y_of(grade: float) -> float:
        return top + (y_high - grade) / (y_high - y_low) * (bottom - top)

    costs = [point.cost_per_1000 or 0.0 for point in paid]
    decade_low = -1 if not paid else math.floor(math.log10(min(costs)))
    decade_high = 2 if not paid else math.ceil(math.log10(max(costs)))
    if decade_high <= decade_low:
        decade_high = decade_low + 1

    def x_of(cost: float) -> float:
        return axis_left + (math.log10(cost) - decade_low) / (decade_high - decade_low) * (axis_right - axis_left)

    def described(point: ValuePoint) -> str:
        if point.is_free:
            price = "free or local"
        elif point.cost_per_1000 is not None:
            price = f"{_money(point.cost_per_1000)} {currency} for 1,000 replies"
        else:
            price = "no price"
        return f"{point.name}: grade {_number(point.score)}, {price}"

    svg = _Svg(430, "Grade and price of a reply, per model", "; ".join(described(point) for point in points), theme)
    svg.text(24, 32, "Grade and price of a reply, per model", 17, theme.ink, weight="600")
    subtitle = f"Price of the chat for 1,000 replies in {currency} (logarithmic axis). The grade axis starts at {plain(y_low)}."
    svg.text(24, 54, subtitle, 12, theme.ink_secondary)
    svg.dot(28, 78, theme.orange, theme.surface)
    svg.text(40, 82, "free or local", 12, theme.ink_secondary)
    svg.dot(150, 78, theme.blue, theme.surface)
    svg.text(162, 82, "paid API", 12, theme.ink_secondary)

    grade = float(math.ceil(y_low))
    while grade <= y_high + 0.001:
        svg.line(plot_left, y_of(grade), axis_right, y_of(grade), theme.grid, 1)
        svg.text(plot_left - 8, y_of(grade) + 4, plain(grade, 0), 11, theme.ink_secondary, "end")
        grade += 1

    for decade in range(decade_low, decade_high + 1):
        cost = 10.0**decade
        svg.line(x_of(cost), top, x_of(cost), bottom, theme.grid, 1)
        svg.text(x_of(cost), bottom + 20, _money(cost), 11, theme.ink_secondary, "middle")

    svg.line(separator_x, top - 6, separator_x, bottom + 6, theme.ink_secondary, 1, dash="3 4")
    svg.text((plot_left + separator_x) / 2, bottom + 20, "free or local", 11, theme.ink_secondary, "middle")
    svg.text(
        (axis_left + axis_right) / 2, bottom + 44, f"price for 1,000 replies ({currency})", 12, theme.ink_secondary, "middle"
    )
    svg.text(14, (top + bottom) / 2, "grade", 12, theme.ink_secondary, "middle", rotate=-90)

    for point in free:
        svg.dot(band_x, y_of(point.score), theme.orange, theme.surface)
        svg.text(band_x + 12, y_of(point.score) + 4, f"{point.name} · {_number(point.score)}", 12, theme.ink)

    # The paid models are drawn from the cheapest, each label at the first place where it meets neither a label already written nor
    # a dot: to the right of its dot, else to the left, else above (to the right, then to the left).
    dots = [(x_of(point.cost_per_1000 or 1.0), y_of(point.score)) for point in paid]
    labels: list[tuple[float, float, float]] = []
    for point in sorted(paid, key=lambda point: point.cost_per_1000 or 0.0):
        x, y = x_of(point.cost_per_1000 or 1.0), y_of(point.score)
        svg.dot(x, y, theme.blue, theme.surface)
        text = f"{point.name} · {_number(point.score)}"
        width = len(text) * 6.4
        places = [
            (x + 12, y + 4, "start", x + 12, x + 12 + width),
            (x - 12, y + 4, "end", x - 12 - width, x - 12),
            (x - 6, y - 12, "start", x - 6, x - 6 + width),
            (x + 6, y - 12, "end", x + 6 - width, x + 6),
        ]
        chosen = next(
            (
                place
                for place in places
                if place[3] >= plot_left and place[4] <= _WIDTH - 8 and not _meets(place[3], place[4], place[1], labels, dots)
            ),
            places[0],
        )
        labels.append((chosen[3], chosen[4], chosen[1]))
        svg.text(chosen[0], chosen[1], text, 12, theme.ink, chosen[2])
    return svg.end()


def _meets(
    left: float, right: float, baseline: float, labels: list[tuple[float, float, float]], dots: list[tuple[float, float]]
) -> bool:
    """Whether a label (its left and right ends, the baseline of its text) lies on a label already written or on a dot."""
    margin, text_height = 4, 14
    on_label = any(
        abs(other[2] - baseline) < text_height and left < other[1] + margin and right > other[0] - margin for other in labels
    )
    return on_label or any(x + 7 > left and x - 7 < right and y + 7 > baseline - 10 and y - 7 < baseline + 4 for x, y in dots)


def latency_svg(bars: Sequence[LatencyBar], theme: ChartTheme) -> str:
    """Time to answer: one bar per model, fastest first, in two parts: the wait until the first text, then the rest of the reply."""
    left, plot_width, top, row_height, bar_height = 200.0, 330.0, 104.0, 30.0, 16.0
    scale_max = 2.0 if not bars else max(2.0, math.ceil(max(bar.total_seconds for bar in bars) / 2) * 2)

    def x_of(seconds: float) -> float:
        return left + seconds / scale_max * plot_width

    bottom = top + len(bars) * row_height

    def described(bar: LatencyBar) -> str:
        first = "" if bar.first_text_seconds is None else f", {_number(bar.first_text_seconds)} seconds until the first text"
        return f"{bar.name}: {_number(bar.total_seconds)} seconds in all{first}"

    svg = _Svg(int(bottom) + 52, "Time to answer, per model", "; ".join(described(bar) for bar in bars), theme)
    svg.text(24, 32, "Time to answer, per model", 17, theme.ink, weight="600")
    subtitle = "Mean of the chat call as Langfuse recorded it, the judge not counted. The latest run of each model."
    svg.text(24, 54, subtitle, 12, theme.ink_secondary)
    svg.square(24, 70, theme.strong)
    svg.text(40, 82, "until the first text", 12, theme.ink_secondary)
    svg.square(170, 70, theme.soft)
    svg.text(186, 82, "until the end of the reply", 12, theme.ink_secondary)

    seconds = 0.0
    while seconds <= scale_max + 0.001:
        svg.line(x_of(seconds), top - 6, x_of(seconds), bottom, theme.grid, 1)
        svg.text(x_of(seconds), bottom + 20, f"{plain(seconds)} s", 11, theme.ink_secondary, "middle")
        seconds += 2

    for index, bar in enumerate(bars):
        y = top + index * row_height + (row_height - bar_height) / 2
        svg.text(left - 12, y + 12, bar.name, 13, theme.ink, "end")
        first = bar.first_text_seconds
        if first is not None and 0 < first < bar.total_seconds:
            # The two parts are separated by a 2 pixel gap of the color of the surface.
            svg.bar(left, y, x_of(first) - left, bar_height, theme.strong)
            svg.bar(x_of(first) + 2, y, x_of(bar.total_seconds) - x_of(first) - 2, bar_height, theme.soft)
        else:
            svg.bar(left, y, x_of(bar.total_seconds) - left, bar_height, theme.soft)
        total = _number(bar.total_seconds)
        detail = f"{total} s · first text {_number(first)} s" if first is not None else f"{total} s"
        svg.text(x_of(bar.total_seconds) + 8, y + 12, detail, 12, theme.ink)
    return svg.end()


def _fingerprint(prompts_file: Path) -> str:
    try:
        return FilePromptProvider(prompts_file.parent, prompts_file).chat_fingerprint()
    except PromptFileError as error:
        raise EvalError(str(error)) from None


def run_charts(options: ChartsOptions, out: TextIO) -> int:
    evals = find_in_repository("evals")
    if evals is None:
        raise EvalError("The evals folder was not found: run the tool from the repository.")
    published = evals / "published"
    runs = [load_run(path) for path in sorted(published.glob("*.json")) if path.name != "latency.json"]
    latencies = read_latency_file(published / "latency.json")
    prices = read_prices(evals / "prices.json")
    baseline = _fingerprint(evals / "prompts" / "baseline.json")
    # Not the default prompts: they go on changing, while the published runs were made with these.
    improved = _fingerprint(evals / "prompts" / "published.json")

    data = build_chart_data(runs, latencies, prices, baseline, improved)
    for note in data.notes:
        out.write(f"Note: {note}\n")
    if not data.quality and not data.value and not data.latency:
        out.write("Nothing to draw.\n")
        return 1

    folder = Path(options.out_folder) if options.out_folder is not None else evals.parent / "docs" / "images" / "evals"
    folder.mkdir(parents=True, exist_ok=True)
    for theme in (LIGHT, DARK):
        for name, svg in (
            (f"quality-{theme.name}.svg", quality_svg(data.quality, theme)),
            (f"value-{theme.name}.svg", value_svg(data.value, data.currency, theme)),
            (f"latency-{theme.name}.svg", latency_svg(data.latency, theme)),
        ):
            path = folder / name
            path.write_text(svg, encoding="utf-8", newline="\n")
            out.write(f"Written: {path}\n")
    return 0
