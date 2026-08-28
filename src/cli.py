"""Command-line interface for O'Reilly book downloader."""

import csv
import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

from .client import OreillyClient, human_delay
from .cookie_auth import load_cookies
from .epub import create_epub

console = Console()

MANIFEST_NAME = ".manifest.json"
MAX_CONSECUTIVE_FAILURES = 3


def extract_book_id(book_input: str) -> str:
    """Extract book ID from URL or direct input."""
    url_pattern = r"learning\.oreilly\.com/library/view/[^/]+/(\d+)"
    match = re.search(url_pattern, book_input)
    if match:
        return match.group(1)

    if re.match(r"^\d+$", book_input):
        return book_input

    isbn_match = re.search(r"(\d{10,13})", book_input)
    if isbn_match:
        return isbn_match.group(1)

    return book_input


def sanitize_filename(name: str) -> str:
    """Create a safe filename from book title."""
    safe = re.sub(r'[<>:"/\\|?*]', "", name)
    safe = re.sub(r"\s+", " ", safe).strip()
    return safe[:100]


def download_book(cookies: Path, book_input: str, output: Path | None = None) -> Path:
    """Download a single book and return the path of the written EPUB."""
    book_id = extract_book_id(book_input)
    console.print(f"[bold]Downloading book:[/] {book_id}")

    session = load_cookies(cookies)

    with OreillyClient(session) as client:
        book_data = client.get_book(book_id)

    if output:
        output_path = output if output.suffix == ".epub" else output.with_suffix(".epub")
    else:
        downloads = Path("downloads")
        downloads.mkdir(exist_ok=True)
        safe_title = sanitize_filename(book_data.metadata.title)
        output_path = downloads / f"{safe_title}.epub"

    create_epub(book_data, output_path)
    return output_path


@dataclass
class BatchResult:
    """Outcome of one row in a batch run."""

    title: str
    book_id: str
    status: str  # downloaded | skipped | failed
    detail: str = ""
    seconds: float = 0.0


@dataclass
class Manifest:
    """Tracks downloaded books so interrupted batches can resume."""

    path: Path
    entries: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, downloads_dir: Path) -> "Manifest":
        path = downloads_dir / MANIFEST_NAME
        entries = {}
        if path.exists():
            try:
                entries = json.loads(path.read_text())
            except (json.JSONDecodeError, OSError):
                console.print(f"[yellow]Warning: could not read {path}, starting fresh[/]")
        return cls(path=path, entries=entries)

    def has(self, book_id: str) -> bool:
        filename = self.entries.get(book_id)
        return bool(filename) and (self.path.parent / filename).exists()

    def add(self, book_id: str, epub_path: Path) -> None:
        self.entries[book_id] = epub_path.name
        self.path.write_text(json.dumps(self.entries, indent=2))


def read_batch_csv(batch_file: Path) -> list[tuple[str, str]]:
    """Read (title, link) pairs from a CSV with a 'link' column."""
    with batch_file.open(newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None or "link" not in reader.fieldnames:
            raise ValueError(f"CSV must have a 'link' column, found: {reader.fieldnames}")
        rows = []
        for row in reader:
            link = (row.get("link") or "").strip()
            title = (row.get("title") or link or "<no title>").strip()
            rows.append((title, link))
    return rows


def download_batch(cookies: Path, batch_file: Path) -> list[BatchResult]:
    """Download every book listed in the CSV, skipping already-downloaded ones."""
    rows = read_batch_csv(batch_file)
    console.print(f"[bold]Batch:[/] {len(rows)} books from {batch_file.name}\n")

    downloads = Path("downloads")
    downloads.mkdir(exist_ok=True)
    manifest = Manifest.load(downloads)

    results: list[BatchResult] = []
    consecutive_failures = 0

    for i, (title, link) in enumerate(rows, start=1):
        console.print(f"\n[bold cyan][{i}/{len(rows)}][/] {title}")

        book_id = extract_book_id(link) if link else ""
        if not book_id or not re.match(r"^\d+$", book_id):
            results.append(BatchResult(title, book_id, "failed", f"no usable book ID in link: {link!r}"))
            continue

        if manifest.has(book_id):
            console.print("[dim]Already downloaded, skipping[/]")
            results.append(BatchResult(title, book_id, "skipped", manifest.entries[book_id]))
            continue

        start = time.monotonic()
        try:
            epub_path = download_book(cookies, book_id)
        except KeyboardInterrupt:
            raise
        except Exception as e:
            elapsed = time.monotonic() - start
            consecutive_failures += 1
            console.print(f"[red]Failed:[/] {e}")
            results.append(BatchResult(title, book_id, "failed", str(e), elapsed))
            if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                console.print(
                    f"\n[bold red]{consecutive_failures} consecutive failures - stopping.[/] "
                    "Your cookies have likely expired. Re-export them from the browser "
                    "and re-run the same command; finished books will be skipped."
                )
                break
            human_delay(2000, 4000)
            continue

        elapsed = time.monotonic() - start
        consecutive_failures = 0
        manifest.add(book_id, epub_path)
        results.append(BatchResult(title, book_id, "downloaded", epub_path.name, elapsed))
        console.print(f"[green]Done in {elapsed:.0f}s:[/] {epub_path}")

        if i < len(rows):
            human_delay(5000, 15000)

    return results


def print_batch_summary(results: list[BatchResult], total_seconds: float) -> None:
    """Print a summary table for a batch run."""
    table = Table(title="Batch summary")
    table.add_column("#", justify="right")
    table.add_column("Title", max_width=45)
    table.add_column("Status")
    table.add_column("Time", justify="right")
    table.add_column("Detail", max_width=50)

    styles = {"downloaded": "green", "skipped": "dim", "failed": "red"}
    for i, r in enumerate(results, start=1):
        table.add_row(
            str(i),
            r.title,
            f"[{styles[r.status]}]{r.status}[/]",
            f"{r.seconds:.0f}s" if r.seconds else "-",
            r.detail,
        )
    console.print(table)

    counts = {s: sum(1 for r in results if r.status == s) for s in styles}
    mins, secs = divmod(int(total_seconds), 60)
    console.print(
        f"\n[bold]Downloaded {counts['downloaded']}, skipped {counts['skipped']}, "
        f"failed {counts['failed']}[/] in {mins}m {secs}s"
    )
    if counts["failed"]:
        console.print("Re-run the same command to retry failures; finished books are skipped.")


@click.command()
@click.argument("book", required=False)
@click.option(
    "-c",
    "--cookies",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Path to cookies.json file",
)
@click.option(
    "-o",
    "--output",
    type=click.Path(path_type=Path),
    help="Output path (defaults to ./downloads/<title>.epub)",
)
@click.option(
    "-b",
    "--batch",
    type=click.Path(exists=True, path_type=Path),
    help="CSV file with a 'link' column of O'Reilly URLs; downloads them all",
)
def main(book: str | None, cookies: Path, output: Path | None, batch: Path | None) -> None:
    """Download O'Reilly books as EPUB.

    BOOK can be a book ID or full O'Reilly URL.

    \b
    Examples:
        oreilly-dl 9781098166298 -c cookies.json
        oreilly-dl "https://learning.oreilly.com/library/view/book/9781098166298/" -c cookies.json
        oreilly-dl -b books.csv -c cookies.json
    """
    if bool(book) == bool(batch):
        raise click.UsageError("Provide either BOOK or --batch, not both.")

    try:
        if batch:
            if output:
                raise click.UsageError("--output is not supported with --batch.")
            start = time.monotonic()
            results = download_batch(cookies, batch)
            print_batch_summary(results, time.monotonic() - start)
            if any(r.status == "failed" for r in results):
                sys.exit(1)
        else:
            output_path = download_book(cookies, book, output)
            console.print(f"\n[bold green]Done:[/] {output_path}")

    except KeyboardInterrupt:
        console.print("\n[yellow]Cancelled[/]")
        sys.exit(130)
    except Exception as e:
        console.print(f"\n[bold red]Error:[/] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
