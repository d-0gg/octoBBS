"""Original pixel art for the row icons.

Every grid is authored here rather than traced from any reference book.  The
SVG uses currentColor, so a row's --tone tints the artwork and a selected bar
inverts it to ink.  The mascot itself is the supplied badge, cropped to a round
128px PNG and served as /static/mascot.png.
"""

from __future__ import annotations

FISH = [
    "..#####......",
    ".#######.##..",
    "########..###",
    "####.####.###",
    "########..###",
    ".#######.##..",
    "..#####......",
]

SEARCH = [
    "..#####...",
    ".#.....#..",
    "#.......#.",
    "#.......#.",
    "#.......#.",
    ".#.....#..",
    "..#####...",
    ".....##...",
    "......##..",
    ".......##.",
]

ARROW = [
    "#.....",
    "##....",
    "###...",
    "####..",
    "###...",
    "##....",
    "#.....",
]


def _path(grid: list[str]) -> str:
    width = max(len(row) for row in grid)
    commands: list[str] = []
    for y, row in enumerate(grid):
        for x, cell in enumerate(row):
            if cell == "#":
                commands.append(f"M{x} {y}h1v1h-1z")
    return "".join(commands), width, len(grid)


def pixel_svg(grid: list[str]) -> str:
    path, width, height = _path(grid)
    return (
        f'<svg class="pixart" viewBox="0 0 {width} {height}" '
        f'preserveAspectRatio="xMidYMid meet" shape-rendering="crispEdges" '
        f'aria-hidden="true" focusable="false">'
        f'<path d="{path}" fill="currentColor"/></svg>'
    )


def fish_svg() -> str:
    return pixel_svg(FISH)


def search_svg() -> str:
    return pixel_svg(SEARCH)


def arrow_svg() -> str:
    return pixel_svg(ARROW)
