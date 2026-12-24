"""CSV files for spreadsheets."""

import csv

from django.http import StreamingHttpResponse


class _Echo:
    """Give each line straight back.

    A large file is then never held in memory.
    """

    def write(self, line):
        return line


def amount(minor):
    """12.34, or -0.50.

    Whole numbers only, so nothing is lost to rounding.
    """
    return (
        f"{'-' if minor < 0 else ''}{abs(minor) // 100}.{abs(minor) % 100:02}"
    )


def text(value):
    """Make text safe to open in a spreadsheet.

    Spreadsheets run a cell that starts like a formula, and customers
    choose their own names.
    """
    value = str(value)
    return (
        f"'{value}"
        if value.lstrip()[:1] in ("=", "+", "-", "@")
        or value[:1] in ("\t", "\r")
        else value
    )


def csv_response(filename, header, rows):
    writer = csv.writer(_Echo())

    def lines():
        # Tells Excel that the file is UTF-8, so names with accents
        # survive.
        yield ("\ufeff")
        yield writer.writerow(header)
        for row in rows:
            yield writer.writerow(row)

    return StreamingHttpResponse(
        lines(),
        content_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )
