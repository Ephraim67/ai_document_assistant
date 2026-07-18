
import csv
import io

from app.parsers.txt import ParsedBlock

ROWS_PER_BLOCK = 50


def parse_csv(raw: bytes) -> list[ParsedBlock]:
    text = raw.decode("utf-8-sig", errors="replace")  # -sig strips Excel's BOM
    reader = csv.reader(io.StringIO(text))

    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        return []

    headers = [h.strip() or f"column_{i+1}" for i, h in enumerate(rows[0])]
    data_rows = rows[1:]

    if not data_rows:  # header-only file: index the headers themselves
        return [ParsedBlock(text="Columns: " + ", ".join(headers))]

    blocks: list[ParsedBlock] = []
    for start in range(0, len(data_rows), ROWS_PER_BLOCK):
        group = data_rows[start : start + ROWS_PER_BLOCK]
        lines = []
        for offset, row in enumerate(group):
            pairs = ", ".join(
                f"{headers[i] if i < len(headers) else f'column_{i+1}'}: {cell.strip()}"
                for i, cell in enumerate(row)
            )
            # +2: 1-based numbering plus the header row
            lines.append(f"Row {start + offset + 2}: {pairs}")
        blocks.append(
            ParsedBlock(text="\n".join(lines), page=start + 2)
        )
    return blocks