# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Reads tools/probe_cl_curve_start_end_render.py's pictures: for each row of each picture, the X where the drawn line
begins and ends, measured against the whole line drawn in the first row (X 0 to 2). Each picture is made a plain PPM by
the runtime's oiiotool first. Usage: measure_curve_start_end.py <probe folder> <oiiotool.exe>"""
import json
import subprocess
import sys
from pathlib import Path


def ppm(path):
    data = path.read_bytes()
    parts, at = [], 0
    while len(parts) < 4:
        while data[at:at + 1].isspace():
            at += 1
        if data[at:at + 1] == b'#':
            at = data.index(b'\n', at) + 1
            continue
        end = at
        while not data[end:end + 1].isspace():
            end += 1
        parts.append(data[at:end])
        at = end
    width, height = int(parts[1]), int(parts[2])
    return width, height, data[at + 1:]


def extent(width, pixels, row_y, band=6, floor=40):
    """The first and last column of a lit pixel within a band of rows around row_y."""
    columns = []
    for y in range(max(0, row_y - band), row_y + band + 1):
        base = y * width * 3
        for x in range(width):
            r, g, b = pixels[base + 3 * x:base + 3 * x + 3]
            if max(r, g, b) > floor:
                columns.append(x)
    return (min(columns), max(columns)) if columns else None


def main():
    folder, oiiotool = Path(sys.argv[1]), sys.argv[2]
    results = {}
    for made in sorted(folder.glob('report-*.json')):
        report = json.loads(made.read_text())
        rows = report['rows']
        for case in report['cases']:
            found = sorted(folder.glob(case['name'] + '*.png'))
            if not found:
                results[case['name']] = 'no picture'
                continue
            plain = folder / (case['name'] + '.ppm')
            subprocess.run([oiiotool, str(found[-1]), '--ch', 'R,G,B', '-d', 'uint8', '-o', str(plain)], check=True)
            width, height, pixels = ppm(plain)
            # The lit bands of rows. The ruler is the one that starts furthest left (the only one from X 0); the picture as
            # oiiotool writes it may be upside down, so the rows are counted away from the ruler, up or down.
            lit = []
            for y in range(height):
                base = y * width * 3
                if any(max(pixels[base + 3 * x:base + 3 * x + 3]) > 40 for x in range(0, width, 2)):
                    lit.append(y)
            bands, start = [], None
            for k, y in enumerate(lit):
                if start is None:
                    start = y
                if k + 1 == len(lit) or lit[k + 1] != y + 1:
                    bands.append((start + y) // 2)
                    start = None
            spans = {band: extent(width, pixels, band) for band in bands}
            spans = {band: span for band, span in spans.items() if span}
            at = min(spans, key=lambda band: spans[band][0]) if spans else None
            measured = {}
            if at is not None:
                # The ruler runs X 0 to 2 with a round end of radius 0.025 at each end; the rows lie 0.2 apart in Y, all at Z 0
                # (one scale throughout), so each row is found from the ruler's, drawn or not. A round row's ends are
                # measured to the line's ends (its round end taken off), a row of polygons as drawn (flat ends).
                ruler = spans[at]
                scale = (ruler[1] - ruler[0]) / 2.05
                origin = ruler[0] + 0.025 * scale
                away = 1 if at < height / 2 else -1
                for k, row in enumerate(rows):
                    centre = int(round(at + away * k * 0.2 * scale))
                    span = extent(width, pixels, centre) if 0 <= centre < height else None
                    cap = 0.0 if row.get('polygons') else 0.025
                    measured[row['row']] = ([round((span[0] - origin) / scale + cap, 3), round((span[1] - origin) / scale - cap, 3)]
                                            if span else None)
            results[case['name']] = {'bands': len(bands), 'rows': measured}
    print(json.dumps(results, indent=1))


if __name__ == '__main__':
    main()
