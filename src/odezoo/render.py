"""How the command line shows things, with rich

Only the command line imports this module, so `import odezoo` does not load rich. Text that comes
from the registry or the user goes into `rich.text.Text`, which never reads it as markup, so a `[`
in a note or a path is printed as it is.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from rich.console import Console
from rich.style import Style
from rich.table import Table
from rich.text import Text

from .errors import FetchError
from .schema import Model, Paper

if TYPE_CHECKING:  # only for the type hints; printing needs nothing from these modules
    from .maintain.check import Report
    from .maintain.upstream import Checked


def console(*, stderr: bool = False) -> Console:
    """Make a console on the current stdout or stderr; one per call, so captured streams are used

    Parameters
    ----------
    stderr : bool, optional
        Whether to write to stderr instead of stdout, by default False

    Returns
    -------
    Console
        The console, without automatic highlighting
    """
    return Console(stderr=stderr, highlight=False)


def symbols(out: Console) -> tuple[str, str, str]:
    """Return success, failure and arrow marks; plain ASCII when the output cannot encode ✓ and ✗

    Parameters
    ----------
    out : Console
        The console the marks will be printed on

    Returns
    -------
    tuple[str, str, str]
        `✓`, `✗` and `→` for a UTF encoding, else `OK`, `FAIL` and `->`
    """
    if out.encoding.lower().replace("-", "").startswith("utf"):
        return ("✓", "✗", "→")
    return ("OK", "FAIL", "->")


def _link(url: str) -> Text:
    """Make a URL clickable, in terminals that support links

    Parameters
    ----------
    url : str
        The URL

    Returns
    -------
    Text
        The URL as text that links to itself
    """
    return Text(url, style=Style(link=url))


def _citation(paper: Paper) -> str:
    """Write a paper as a one-line citation

    Parameters
    ----------
    paper : Paper
        The paper

    Returns
    -------
    str
        Authors (year). Title. Journal.
    """
    return f"{', '.join(paper.authors)} ({paper.year}). {paper.title}. {paper.journal}."


def print_models(models: Sequence[Model], out: Console, *, pager: bool = True) -> None:
    """Print models as a table of id, name, year, formats and categories

    On a terminal, a table taller than the screen is shown in the system pager (`$PAGER`, else
    `less` or `more`), as git does.

    Parameters
    ----------
    models : Sequence[Model]
        The models, in the order to print them
    out : Console
        Where to print
    pager : bool, optional
        Whether a table taller than the terminal may be shown in the pager, by default True
    """
    table = Table()
    table.add_column("ID", no_wrap=True, style="bold cyan")
    table.add_column("Name")
    table.add_column("Year", justify="right")
    table.add_column("Formats", style="green")
    table.add_column("Categories", style="magenta")
    for m in models:
        table.add_row(
            Text(m.id),
            Text(m.name),
            str(m.paper.year) if m.paper else "",
            ", ".join(m.formats),
            ", ".join(m.categories),
        )
    if pager and out.is_terminal and len(out.render_lines(table, pad=False)) >= out.height:
        # For less, as git sets it: keep colours (R), quit if it fits (F), leave the table on
        # the screen (X). Python 3.13 and later pass less options of their own, with -R.
        os.environ.setdefault("LESS", "FRX")
        # Windows' pager, more, would print colour codes as text.
        with out.pager(styles=sys.platform != "win32"):
            out.print(table)
        return
    out.print(table)


def print_values(field: str, counts: Mapping[str, int], out: Console) -> None:
    """Print each value of a field and how many models have it

    Parameters
    ----------
    field : str
        The field, such as `species`
    counts : Mapping[str, int]
        Each value and its number of models, in the order to print them
    out : Console
        Where to print
    """
    table = Table()
    table.add_column(field.replace("_", " ").capitalize(), style="bold cyan")
    table.add_column("Models", justify="right")
    for value, count in counts.items():
        table.add_row(Text(value), str(count))
    out.print(table)


def print_model(model: Model, out: Console, *, family: Sequence[str] = ()) -> None:
    """Print one model: its details, then a table of its versions

    Parameters
    ----------
    model : Model
        The model
    out : Console
        Where to print
    family : Sequence[str], optional
        The ids of the other models in its family, by default none
    """
    out.print(Text.assemble((model.name, "bold"), f"  ({model.id})"))
    rows: list[tuple[str, Text | str]] = []
    if model.family:
        others = f" (also {', '.join(family)})" if family else ""
        rows.append(("Family", Text(model.family + others)))
    if model.paper:
        rows.append(("Paper", Text(_citation(model.paper))))
        if model.paper.doi:
            rows.append(("DOI", _link(f"https://doi.org/{model.paper.doi}")))
        if model.paper.pubmed:
            rows.append(("PubMed", _link(f"https://pubmed.ncbi.nlm.nih.gov/{model.paper.pubmed}/")))
    for ref in model.references:
        note = f" ({ref.note})" if ref.note else ""
        rows.append(("Reference", Text(_citation(ref) + note)))
    rows.append(("Categories", ", ".join(model.categories)))
    if model.keywords:
        rows.append(("Keywords", Text(", ".join(model.keywords))))
    if model.species:
        rows.append(("Species", Text(model.species)))
    if model.cell_type:
        rows.append(("Cell type", Text(model.cell_type)))
    rows.append(("Reviewed", "yes" if model.reviewed else "no"))
    if model.description:
        rows.append(("Description", Text(model.description)))
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold")
    grid.add_column()
    for label, value in rows:
        grid.add_row(label, value)
    out.print(grid)

    # Columns that are empty for every version are left out; URLs wrap rather than being cut.
    derived = any(v.derived_from for v in model.versions)
    notes = any(v.notes for v in model.versions)
    versions = Table(title="Versions", title_justify="left")
    versions.add_column("Version", no_wrap=True)
    versions.add_column("Format", no_wrap=True)
    versions.add_column("Added", no_wrap=True)
    versions.add_column("Licence", no_wrap=True)
    if derived:
        versions.add_column("Derived from")
    if notes:
        versions.add_column("Notes")
    versions.add_column("Source", overflow="fold")
    for v in model.versions:
        default = " (default)" if v.id == model.default_version else ""
        unit = f" ({v.known_time_unit})" if v.known_time_unit else ""
        cells: list[Text | str] = [Text(v.id + default), v.format + unit, v.added.isoformat()]
        cells.append(Text(v.license))
        if derived:
            cells.append(Text(v.derived_from or ""))
        if notes:
            cells.append(Text(v.notes or ""))
        cells.append(_link(v.source.page_url()) if v.source else "this repository")
        versions.add_row(*cells)
    out.print(versions)

    for v in model.versions:
        comp = v.composition
        if comp is not None:
            table = Table(title=f"Composition of {v.id}", title_justify="left")
            for column in ["Part", "Model", "Version", "Time unit", "Renamed"]:
                table.add_column(column)
            for part in comp.parts:
                renamed = ", ".join(f"{old} \u2192 {new}" for old, new in part.rename.items())
                table.add_row(
                    Text(part.name),
                    Text(part.model),
                    Text(part.version),
                    part.time_unit,
                    Text(renamed),
                )
            out.print(table)
            myokit = f" (myokit {comp.myokit})" if comp.myokit else ""
            out.print(
                Text(f"Glue {comp.glue}; composed in {comp.time_unit} by gotranx {comp.gotranx}")
                + Text(myokit)
            )
        if v.splits:
            splits = Table(title=f"Splits of {v.id}", title_justify="left")
            for column in ["Split", "Inputs", "Outputs", "Description"]:
                splits.add_column(column)
            for name, split in v.splits.items():
                splits.add_row(
                    Text(name),
                    Text(", ".join(split.inputs)),
                    Text(", ".join(split.outputs)),
                    Text(split.description or ""),
                )
            out.print(splits)


def print_fetched(model_id: str, path: Path, out: Console) -> None:
    """Print that a model's file was fetched, and where it is

    Parameters
    ----------
    model_id : str
        The model id, as it was asked for
    path : Path
        Where the file is
    out : Console
        Where to print
    """
    ok, _, arrow = symbols(out)
    # soft_wrap: a path split over two lines is a broken path for whoever copies or parses it.
    out.print(Text.assemble((ok, "bold green"), f" {model_id} {arrow} {path}"), soft_wrap=True)


def print_error(error: Exception, out: Console, *, prefix: str = "") -> None:
    """Print an error on one line, and for a `FetchError` a table of the places tried

    Parameters
    ----------
    error : Exception
        The error
    out : Console
        Where to print
    prefix : str, optional
        Text to put before the message, such as the model id; by default none
    """
    _, fail, _ = symbols(out)
    if isinstance(error, FetchError):
        message = f"could not fetch {error.model_id} {error.version_id}"
    else:
        message = str(error)
    out.print(Text.assemble((fail, "bold red"), f" {prefix}{message}"), soft_wrap=True)
    if isinstance(error, FetchError) and error.attempts:
        table = Table("Tried", "Why it failed")
        for attempt in error.attempts:
            table.add_row(Text(attempt.source), Text(attempt.reason))
        out.print(table)


def print_report(report: Report, out: Console) -> None:
    """Print what `odezoo registry check` found: errors, warnings, then the counts

    Parameters
    ----------
    report : Report
        The report
    out : Console
        Where to print
    """
    for error in report.errors:
        out.print(Text(error, style="red"))
    for warning in report.warnings:
        out.print(Text(warning, style="yellow"))
    out.print(
        f"{report.checked} models checked, {len(report.errors)} errors, "
        f"{len(report.warnings)} warnings"
    )


def print_upstream(results: Sequence[Checked], out: Console) -> None:
    """Print what `odezoo registry upstream` found: a table, failures first, then the counts

    Parameters
    ----------
    results : Sequence[Checked]
        One result per version that was checked
    out : Console
        Where to print
    """
    if not results:
        out.print("No upstream versions to check.")
        return
    ok, fail, _ = symbols(out)
    table = Table()
    table.add_column("", no_wrap=True)
    table.add_column("Model", no_wrap=True)
    table.add_column("Version", no_wrap=True)
    table.add_column("Problem")
    table.add_column("URL", overflow="fold")
    for r in sorted(results, key=lambda r: r.problem is None):
        mark = Text(ok, style="green") if r.problem is None else Text(fail, style="bold red")
        table.add_row(mark, Text(r.model), Text(r.version), Text(r.problem or ""), _link(r.url))
    out.print(table)
    failed = sum(r.problem is not None for r in results)
    out.print(f"{len(results)} checked, {failed} failed")
