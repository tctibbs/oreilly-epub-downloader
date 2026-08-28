# O'Reilly EPUB Downloader

![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

A CLI to download O'Reilly books as EPUB for offline reading. Uses cookie-based authentication to access your subscription content and generates clean EPUBs with images, cover art, and proper chapter structure.

## Installation

```bash
pip install -e .
```

## Usage

### 1. Export cookies from O'Reilly

1. Log into https://learning.oreilly.com in your browser
2. Open Developer Tools (Cmd+Option+I)
3. Go to Console and run:
   ```javascript
   JSON.stringify(Object.fromEntries(document.cookie.split('; ').map(c => c.split('='))))
   ```
4. Save the output to `cookies.json`

### 2. Download books

```bash
# By book ID
oreilly-dl 9781098166298 -c cookies.json

# By URL
oreilly-dl "https://learning.oreilly.com/library/view/ai-engineering/9781098166298/" -c cookies.json

# Custom output path
oreilly-dl 9781098166298 -c cookies.json -o "My Book.epub"
```

Example output:

![Example output](assets/example.png)

Books are saved to `./downloads/` by default.

### 3. Batch downloads

Download an entire reading list from a CSV (any CSV with a `link` column of O'Reilly URLs; a `title` column is used for display if present):

```bash
oreilly-dl -b books.csv -c cookies.json
```

Books are downloaded sequentially with pacing between requests. Progress is tracked in `downloads/.manifest.json`, so already-downloaded books are skipped — interrupt and re-run the same command any time to resume. After 3 consecutive failures the batch stops (usually expired cookies): re-export cookies and re-run to pick up where it left off. A summary table of downloaded/skipped/failed books prints at the end.

## Finding Book IDs

The book ID is the number in the O'Reilly URL:
- URL: `https://learning.oreilly.com/library/view/ai-engineering/9781098166298/`
- Book ID: `9781098166298`

## Refreshing Cookies

Cookies expire periodically. When downloads fail, re-export cookies from your browser.

## Requirements

- Python 3.11+
- Active O'Reilly Learning subscription
