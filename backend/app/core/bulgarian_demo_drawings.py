"""Drawings, a BIM model and a quantity bill for the complete Bulgarian demo.

Engineers learn the platform fastest by watching quantities travel from a
drawing into a bill. The complete walkthrough therefore ships one typical floor
of block A three ways, all generated from the single plan defined below:

* ``А-101_Блок_А_типов_етаж.pdf``: an A3 sheet at 1:100 for PDF takeoff,
* ``А-101_Блок_А_типов_етаж.dxf``: the same floor in millimetres, with
  Bulgarian layers and window/door blocks, for DWG/DXF takeoff,
* ``Блок_А.ifc``: block A's six storeys as a valid IFC2X3 model with
  extruded geometry, base quantities and materials, for the BIM hub.

Each file is stored where a real upload would put it and gets the records an
engineer would create on it: measurements on the PDF, annotations on the DXF
(read back off the app's own DXF parser), elements with quantities on the
model. A separate quantity bill (``количествена сметка``, quantities only)
then carries one line per extracted quantity, linked back to its measurement,
annotation or elements the way the takeoff tools and the BIM link write them,
so the grid shows the source badge and the quantity can be traced to the
drawing it came from. The priced КСС of the walkthrough is left untouched.

Every number below is derived from the plan geometry, so the PDF, the DXF, the
IFC and the bill cannot disagree; the tests check that they do not.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ══ The plan ══════════════════════════════════════════════════════════════
# Plan space: metres, origin at the building's outer south-west corner,
# x to the east, y to the north.

WIDTH = 26.5
DEPTH = 16.4
FLOOR_HEIGHT = 3.0
SLAB = 0.20
ROOF_SLAB = 0.25
STOREYS = 6
WALL_HEIGHT = FLOOR_HEIGHT - SLAB

PDF_NAME = "А-101_Блок_А_типов_етаж.pdf"
DXF_NAME = "А-101_Блок_А_типов_етаж.dxf"
IFC_NAME = "Блок_А.ifc"

#: Type references (Pset_*Common.Reference) as they appear on the drawings.
WALL_REFERENCE = {"external": "ВС-30", "core": "СБ-25", "internal": "ВТ-20", "partition": "ПР-12"}
LEAF_DEPTH = {"window": 0.08, "entrance_door": 0.06, "core_door": 0.06, "interior_door": 0.04}

MATERIALS = {
    "external": ("Външна стена — керамични блокове 30 cm", "Керамични блокове", 0.30),
    "core": ("Стена на ядрото — стоманобетон C25/30", "Стоманобетон C25/30", 0.25),
    "internal": ("Вътрешна стена — керамични блокове 20 cm", "Керамични блокове", 0.20),
    "partition": ("Преградна стена — керамични блокове 12 cm", "Керамични блокове", 0.12),
}


@dataclass(frozen=True)
class Wall:
    key: str
    kind: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def along_x(self) -> bool:
        return (self.x1 - self.x0) >= (self.y1 - self.y0)

    def __post_init__(self) -> None:
        for name in ("x0", "y0", "x1", "y1"):
            object.__setattr__(self, name, round(getattr(self, name), 4))

    @property
    def length(self) -> float:
        return round(max(self.x1 - self.x0, self.y1 - self.y0), 4)

    @property
    def thickness(self) -> float:
        return round(min(self.x1 - self.x0, self.y1 - self.y0), 4)

    @property
    def centerline(self) -> tuple[tuple[float, float], tuple[float, float]]:
        if self.along_x:
            y = (self.y0 + self.y1) / 2
            return (self.x0, y), (self.x1, y)
        x = (self.x0 + self.x1) / 2
        return (x, self.y0), (x, self.y1)


@dataclass(frozen=True)
class Opening:
    key: str
    kind: str  # window | entrance_door | core_door | interior_door
    wall: str
    start: float  # along the wall's axis
    end: float
    height: float
    sill: float

    @property
    def width(self) -> float:
        return round(self.end - self.start, 4)

    @property
    def area(self) -> float:
        return round(self.width * self.height, 4)


@dataclass(frozen=True)
class Room:
    key: str
    label: str
    name: str
    kind: str  # apartment | corridor | core
    x0: float
    y0: float
    x1: float
    y1: float
    label_at: tuple[float, float] | None = None

    @property
    def area(self) -> Decimal:
        return _q2((_d(self.x1) - _d(self.x0)) * (_d(self.y1) - _d(self.y0)))

    @property
    def polygon(self) -> list[tuple[float, float]]:
        return [(self.x0, self.y0), (self.x1, self.y0), (self.x1, self.y1), (self.x0, self.y1)]

    @property
    def center(self) -> tuple[float, float]:
        return self.label_at or ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)


WALLS: tuple[Wall, ...] = (
    Wall("EXT-S", "external", 0.0, 0.0, WIDTH, 0.30),
    Wall("EXT-N", "external", 0.0, DEPTH - 0.30, WIDTH, DEPTH),
    Wall("EXT-W", "external", 0.0, 0.30, 0.30, DEPTH - 0.30),
    Wall("EXT-E", "external", WIDTH - 0.30, 0.30, WIDTH, DEPTH - 0.30),
    Wall("COR-S", "internal", 0.30, 7.05, WIDTH - 0.30, 7.25),
    Wall("COR-N", "internal", 0.30, 8.85, WIDTH - 0.30, 9.05),
    Wall("SEP-S", "internal", 13.15, 0.30, 13.35, 7.05),
    Wall("CORE-W", "core", 7.25, 9.05, 7.50, DEPTH - 0.30),
    Wall("CORE-E", "core", 12.00, 9.05, 12.25, DEPTH - 0.30),
    Wall("P1", "partition", 6.50, 0.30, 6.62, 7.05),
    Wall("P2", "partition", 9.80, 3.20, 9.92, 7.05),
    Wall("P3", "partition", 19.88, 0.30, 20.00, 7.05),
    Wall("P4", "partition", 16.58, 3.20, 16.70, 7.05),
    Wall("P5", "partition", 0.30, 12.50, 7.25, 12.62),
    Wall("P6", "partition", 17.00, 9.05, 17.12, DEPTH - 0.30),
    Wall("P7", "partition", 21.50, 9.05, 21.62, DEPTH - 0.30),
)

OPENINGS: tuple[Opening, ...] = (
    # South façade (apartments 1 and 2, mirrored about the party wall)
    Opening("S1", "window", "EXT-S", 1.50, 3.30, 1.50, 0.90),
    Opening("S2", "window", "EXT-S", 4.20, 6.00, 1.50, 0.90),
    Opening("S3", "window", "EXT-S", 8.00, 9.50, 1.50, 0.90),
    Opening("S4", "window", "EXT-S", 10.80, 12.60, 1.50, 0.90),
    Opening("S5", "window", "EXT-S", 13.90, 15.70, 1.50, 0.90),
    Opening("S6", "window", "EXT-S", 17.00, 18.50, 1.50, 0.90),
    Opening("S7", "window", "EXT-S", 20.50, 22.30, 1.50, 0.90),
    Opening("S8", "window", "EXT-S", 23.20, 25.00, 1.50, 0.90),
    # North façade (apartments 3 and 4, stair)
    Opening("N1", "window", "EXT-N", 1.20, 3.00, 1.50, 0.90),
    Opening("N2", "window", "EXT-N", 4.50, 6.00, 1.50, 0.90),
    Opening("N3", "window", "EXT-N", 9.15, 10.35, 1.50, 0.90),
    Opening("N4", "window", "EXT-N", 13.50, 15.30, 1.50, 0.90),
    Opening("N5", "window", "EXT-N", 18.00, 19.80, 1.50, 0.90),
    Opening("N6", "window", "EXT-N", 22.50, 24.30, 1.50, 0.90),
    # Gable walls
    Opening("W1", "window", "EXT-W", 3.00, 4.20, 1.50, 0.90),
    Opening("W2", "window", "EXT-W", 13.40, 14.60, 1.50, 0.90),
    Opening("E1", "window", "EXT-E", 3.00, 4.20, 1.50, 0.90),
    Opening("E2", "window", "EXT-E", 13.40, 14.60, 1.50, 0.90),
    # Apartment entrances and the stair door, off the corridor
    Opening("D1", "entrance_door", "COR-S", 11.00, 12.00, 2.10, 0.0),
    Opening("D2", "entrance_door", "COR-S", 14.50, 15.50, 2.10, 0.0),
    Opening("D3", "entrance_door", "COR-N", 5.50, 6.50, 2.10, 0.0),
    Opening("D4", "entrance_door", "COR-N", 13.00, 14.00, 2.10, 0.0),
    Opening("D5", "core_door", "COR-N", 9.15, 10.35, 2.10, 0.0),
    # Interior doors
    Opening("I1", "interior_door", "P1", 5.80, 6.60, 2.05, 0.0),
    Opening("I2", "interior_door", "P2", 5.80, 6.60, 2.05, 0.0),
    Opening("I3", "interior_door", "P3", 5.80, 6.60, 2.05, 0.0),
    Opening("I4", "interior_door", "P4", 5.80, 6.60, 2.05, 0.0),
    Opening("I5", "interior_door", "P5", 5.80, 6.60, 2.05, 0.0),
    Opening("I6", "interior_door", "P6", 9.40, 10.20, 2.05, 0.0),
    Opening("I7", "interior_door", "P7", 9.40, 10.20, 2.05, 0.0),
)

ROOMS: tuple[Room, ...] = (
    Room("A1", "Ап. 1", "Апартамент 1 (тристаен)", "apartment", 0.30, 0.30, 13.15, 7.05, (3.40, 3.65)),
    Room("A2", "Ап. 2", "Апартамент 2 (тристаен)", "apartment", 13.35, 0.30, 26.20, 7.05, (23.10, 3.65)),
    Room("A3", "Ап. 3", "Апартамент 3 (двустаен)", "apartment", 0.30, 9.05, 7.25, 16.10, (3.78, 10.75)),
    Room("A4", "Ап. 4", "Апартамент 4 (четиристаен)", "apartment", 12.25, 9.05, 26.20, 16.10, (19.25, 12.55)),
    Room("CO", "Коридор", "Етажен коридор", "corridor", 0.30, 7.25, 26.20, 8.85),
    Room("ST", "Стълбище", "Стълбище и асансьор", "core", 7.50, 9.05, 12.00, 16.10, (10.95, 11.40)),
)

WALLS_BY_KEY = {wall.key: wall for wall in WALLS}


def _d(value: float) -> Decimal:
    return Decimal(str(round(value, 4)))


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _bg(value: Decimal | float, places: int = 2) -> str:
    """Bulgarian number format: decimal comma, thin grouping space."""
    text = f"{Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP):,.{places}f}"
    return text.replace(",", " ").replace(".", ",")


def opening_rect(opening: Opening) -> tuple[float, float, float, float]:
    wall = WALLS_BY_KEY[opening.wall]
    if wall.along_x:
        return opening.start, wall.y0, opening.end, wall.y1
    return wall.x0, opening.start, wall.x1, opening.end


def openings_in(wall: Wall) -> list[Opening]:
    return sorted((o for o in OPENINGS if o.wall == wall.key), key=lambda o: o.start)


def opening_reference(opening: Opening) -> str:
    if opening.kind == "window":
        return {1.8: "П1", 1.5: "П2", 1.2: "П3"}[round(opening.width, 2)]
    return {"entrance_door": "В1", "core_door": "В2", "interior_door": "В3"}[opening.kind]


def _wall_box(wall: Wall, u0: float, u1: float, z0: float, z1: float, inflate: float = 0.0):
    """A box spanning ``u0..u1`` along a wall's axis, through its thickness."""
    if wall.along_x:
        return (u0, wall.y0 - inflate, z0, u1, wall.y1 + inflate, z1)
    return (wall.x0 - inflate, u0, z0, wall.x1 + inflate, u1, z1)


def wall_pieces(wall: Wall, base: float) -> tuple[tuple[float, ...], ...]:
    """The wall's solid between ``base`` and ``base + WALL_HEIGHT``, openings left out."""
    start = wall.x0 if wall.along_x else wall.y0
    end = wall.x1 if wall.along_x else wall.y1
    top = base + WALL_HEIGHT
    pieces = []
    cursor = start
    for opening in openings_in(wall):
        if opening.start > cursor:
            pieces.append(_wall_box(wall, cursor, opening.start, base, top))
        if opening.sill > 0:
            pieces.append(_wall_box(wall, opening.start, opening.end, base, base + opening.sill))
        head = base + opening.sill + opening.height
        if head < top:
            pieces.append(_wall_box(wall, opening.start, opening.end, head, top))
        cursor = opening.end
    if cursor < end:
        pieces.append(_wall_box(wall, cursor, end, base, top))
    return tuple(tuple(round(v, 4) for v in piece) for piece in pieces)


def wall_net_side_area(wall: Wall) -> float:
    return round(wall.length * WALL_HEIGHT - sum(o.area for o in openings_in(wall)), 4)


def facade_perimeter() -> list[tuple[float, float]]:
    return [(0.0, 0.0), (WIDTH, 0.0), (WIDTH, DEPTH), (0.0, DEPTH), (0.0, 0.0)]


def external_centerline_loop() -> list[tuple[float, float]]:
    inset = 0.15
    return [
        (inset, inset),
        (WIDTH - inset, inset),
        (WIDTH - inset, DEPTH - inset),
        (inset, DEPTH - inset),
        (inset, inset),
    ]


def opening_center(opening: Opening) -> tuple[float, float]:
    x0, y0, x1, y1 = opening_rect(opening)
    return (x0 + x1) / 2, (y0 + y1) / 2


# ══ PDF (A3, 1:100) ═══════════════════════════════════════════════════════

PAGE_W_PT = 1190.5511811023622
PAGE_H_PT = 841.8897637795275
PT_PER_M = 72.0 / (0.0254 * 100)
ORIGIN_X_PT = 110.0
ORIGIN_Y_PT = 250.0


def _pdf_xy(x: float, y: float) -> tuple[float, float]:
    return ORIGIN_X_PT + x * PT_PER_M, ORIGIN_Y_PT + y * PT_PER_M


def viewer_points(points: list[tuple[float, float]]) -> list[dict[str, float]]:
    """Plan metres → takeoff viewer space (PDF points, origin top-left, y down)."""
    out = []
    for x, y in points:
        px, py = _pdf_xy(x, y)
        out.append({"x": round(px, 3), "y": round(PAGE_H_PT - py, 3)})
    return out


def _fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    fonts = Path(__file__).resolve().parent / "fonts"
    if "DejaVuSans" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("DejaVuSans", str(fonts / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", str(fonts / "DejaVuSans-Bold.ttf")))
    return "DejaVuSans", "DejaVuSans-Bold"


def render_plan_pdf(today: date) -> bytes:
    """Draw the typical floor of block A on an A3 sheet at 1:100."""
    from reportlab.lib.colors import Color, black, white
    from reportlab.pdfgen import canvas

    regular, bold = _fonts()
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=(PAGE_W_PT, PAGE_H_PT))
    c.setTitle("ДЕМО — А-101 Блок А, типов етаж")
    c.setAuthor("ДЕМО Архитекти (измислен проектант)")

    def rect_m(x0, y0, x1, y1, fill, stroke=None, width=0.6):
        px0, py0 = _pdf_xy(x0, y0)
        px1, py1 = _pdf_xy(x1, y1)
        c.setFillColor(fill)
        if stroke is None:
            c.rect(px0, py0, px1 - px0, py1 - py0, stroke=0, fill=1)
        else:
            c.setStrokeColor(stroke)
            c.setLineWidth(width)
            c.rect(px0, py0, px1 - px0, py1 - py0, stroke=1, fill=1)

    def line_m(x0, y0, x1, y1, width=0.4, color=black):
        c.setStrokeColor(color)
        c.setLineWidth(width)
        c.line(*_pdf_xy(x0, y0), *_pdf_xy(x1, y1))

    # Sheet frame
    c.setStrokeColor(black)
    c.setLineWidth(1.2)
    c.rect(20, 20, PAGE_W_PT - 40, PAGE_H_PT - 40)

    # Room fills
    fills = {"apartment": Color(0.95, 0.97, 1.0), "corridor": Color(0.97, 0.97, 0.93), "core": Color(0.93, 0.93, 0.93)}
    for room in ROOMS:
        rect_m(room.x0, room.y0, room.x1, room.y1, fills[room.kind])

    # Walls
    shades = {
        "external": Color(0.45, 0.45, 0.45),
        "core": Color(0.12, 0.12, 0.12),
        "internal": Color(0.6, 0.6, 0.6),
        "partition": Color(0.75, 0.75, 0.75),
    }
    for wall in WALLS:
        rect_m(wall.x0, wall.y0, wall.x1, wall.y1, shades[wall.kind], stroke=black, width=0.5)

    # Openings: cut the wall, then draw the symbol
    for opening in OPENINGS:
        x0, y0, x1, y1 = opening_rect(opening)
        rect_m(x0, y0, x1, y1, white)
        wall = WALLS_BY_KEY[opening.wall]
        if opening.kind == "window":
            if wall.along_x:
                for offset in (0.33, 0.66):
                    y = y0 + (y1 - y0) * offset
                    line_m(x0, y, x1, y, 0.5)
                line_m(x0, y0, x0, y1, 0.5)
                line_m(x1, y0, x1, y1, 0.5)
            else:
                for offset in (0.33, 0.66):
                    x = x0 + (x1 - x0) * offset
                    line_m(x, y0, x, y1, 0.5)
                line_m(x0, y0, x1, y0, 0.5)
                line_m(x0, y1, x1, y1, 0.5)
        else:
            # Door leaf and swing, hinged at the opening's start
            c.setStrokeColor(black)
            c.setLineWidth(0.5)
            if wall.along_x:
                hx, hy = _pdf_xy(opening.start, y0 if opening.wall == "COR-S" else y1)
                sign = -1 if opening.wall == "COR-S" else 1
                leaf = opening.width * PT_PER_M
                c.line(hx, hy, hx, hy + sign * leaf)
                path = c.beginPath()
                start, extent = (0, 90) if sign > 0 else (270, 90)
                path.arc(hx - leaf, hy - leaf, hx + leaf, hy + leaf, startAng=start, extent=extent)
                c.drawPath(path, stroke=1, fill=0)
            else:
                hx, hy = _pdf_xy(x1, opening.start)
                leaf = opening.width * PT_PER_M
                c.line(hx, hy, hx + leaf, hy)
                path = c.beginPath()
                path.arc(hx - leaf, hy - leaf, hx + leaf, hy + leaf, startAng=0, extent=90)
                c.drawPath(path, stroke=1, fill=0)

    # Stair treads and lift shaft in the core
    for i in range(20):
        y = 9.6 + i * 0.28
        line_m(7.7, y, 9.6, y, 0.3)
    line_m(9.6, 9.6, 9.6, 9.6 + 19 * 0.28, 0.4)
    rect_m(10.3, 13.9, 11.8, 15.6, white, stroke=black, width=0.6)
    line_m(10.3, 13.9, 11.8, 15.6, 0.3)
    line_m(10.3, 15.6, 11.8, 13.9, 0.3)

    # Room labels with net areas
    for room in ROOMS:
        cx, cy = _pdf_xy(*room.center)
        c.setFillColor(black)
        c.setFont(bold, 10)
        c.drawCentredString(cx, cy + 4, room.label)
        c.setFont(regular, 8)
        c.drawCentredString(cx, cy - 8, f"{_bg(room.area)} м²")

    # Dimension chains (cm)
    def dim(x0, y0, x1, y1, text, offset):
        px0, py0 = _pdf_xy(x0, y0)
        px1, py1 = _pdf_xy(x1, y1)
        c.setStrokeColor(black)
        c.setLineWidth(0.4)
        if py0 == py1:
            y = py0 + offset
            c.line(px0, y, px1, y)
            for px in (px0, px1):
                c.line(px, y - 4, px, y + 4)
                c.line(px - 3, y - 3, px + 3, y + 3)
            c.setFont(regular, 8)
            c.drawCentredString((px0 + px1) / 2, y + 3, text)
        else:
            x = px0 + offset
            c.line(x, py0, x, py1)
            for py in (py0, py1):
                c.line(x - 4, py, x + 4, py)
                c.line(x - 3, py - 3, x + 3, py + 3)
            c.saveState()
            c.translate(x - 3, (py0 + py1) / 2)
            c.rotate(90)
            c.setFont(regular, 8)
            c.drawCentredString(0, 0, text)
            c.restoreState()

    dim(0, 0, WIDTH, 0, f"{round(WIDTH * 100)}", -45)
    dim(0, 0, 13.25, 0, "1325", -25)
    dim(13.25, 0, WIDTH, 0, "1325", -25)
    dim(0, 0, 0, DEPTH, f"{round(DEPTH * 100)}", -45)
    dim(0, 0, 0, 7.15, "715", -25)
    dim(0, 7.15, 0, 8.95, "180", -25)
    dim(0, 8.95, 0, DEPTH, "745", -25)

    # North arrow
    nx, ny = 940.0, 720.0
    c.setLineWidth(1)
    c.line(nx, ny - 25, nx, ny + 25)
    path = c.beginPath()
    path.moveTo(nx, ny + 30)
    path.lineTo(nx - 8, ny + 12)
    path.lineTo(nx + 8, ny + 12)
    path.close()
    c.setFillColor(black)
    c.drawPath(path, stroke=0, fill=1)
    c.setFont(bold, 12)
    c.drawCentredString(nx, ny + 36, "С")

    # Scale bar (5 m)
    bx, by = 900.0, 620.0
    for i in range(5):
        c.setFillColor(black if i % 2 == 0 else white)
        c.rect(bx + i * PT_PER_M, by, PT_PER_M, 5, stroke=1, fill=1)
    c.setFillColor(black)
    c.setFont(regular, 8)
    c.drawString(bx, by + 9, "0")
    c.drawString(bx + 5 * PT_PER_M - 8, by + 9, "5 м")

    # Legend
    legend = (
        (shades["external"], "Външни стени — керамични блокове 30 cm"),
        (shades["core"], "Стоманобетон C25/30 — ядро"),
        (shades["internal"], "Вътрешни стени — 20 cm"),
        (shades["partition"], "Преградни стени — 12 cm"),
    )
    lx, ly = 900.0, 560.0
    c.setFont(regular, 8)
    for index, (shade, text) in enumerate(legend):
        c.setFillColor(shade)
        c.rect(lx, ly - index * 16, 18, 8, stroke=1, fill=1)
        c.setFillColor(black)
        c.drawString(lx + 24, ly - index * 16 + 1, text)

    # Title block
    tx, ty, tw, th = 880.0, 30.0, 290.0, 230.0
    c.setLineWidth(0.8)
    c.rect(tx, ty, tw, th)
    rows = (
        (bold, 11, "ДЕМО — ЖК „Витоша“, София"),
        (regular, 9, "Измислен учебен проект — не е за строителство"),
        (bold, 10, "Блок А — разпределение на типов етаж"),
        (regular, 9, "Етажи 1–6, кота ±0,00 … +15,00"),
        (regular, 9, "Част: Архитектурна · Фаза: Работен проект"),
        (regular, 9, f"РЗП на етаж: {_bg(Decimal(str(WIDTH)) * Decimal(str(DEPTH)))} м²"),
        (regular, 9, "Мащаб: М 1:100 · Формат: А3"),
        (bold, 14, "Лист А-101"),
        (regular, 8, f"Издаден: {today.strftime('%d.%m.%Y')} · ДЕМО Архитекти"),
    )
    y = ty + th - 22
    for font, size, text in rows:
        c.setFont(font, size)
        c.drawString(tx + 12, y, text)
        y -= 24 if size >= 12 else 22
    c.setFont(regular, 7)
    c.setFillColor(Color(0.4, 0.4, 0.4))
    c.drawString(30, 30, "Демонстрационен чертеж за PDF измерване: размерите и количествата са измислени.")
    c.showPage()
    c.save()
    return buffer.getvalue()


# ══ DXF (millimetres, Bulgarian layers) ═══════════════════════════════════

DXF_LAYERS = {
    "А-СТЕНИ-ВЪНШНИ": 8,
    "А-СТЕНИ-ЯДРО": 7,
    "А-СТЕНИ-ВЪТРЕШНИ": 9,
    "А-ПРЕГРАДНИ": 252,
    "А-ОСИ-СТЕНИ": 1,
    "А-ПРОЗОРЦИ": 4,
    "А-ВРАТИ": 30,
    "А-ПОМЕЩЕНИЯ": 3,
    "А-ТЕКСТ": 7,
    "А-КОНТУР": 6,
    "А-КОТИ": 2,
    "А-РАМКА": 7,
}
WALL_LAYER = {
    "external": "А-СТЕНИ-ВЪНШНИ",
    "core": "А-СТЕНИ-ЯДРО",
    "internal": "А-СТЕНИ-ВЪТРЕШНИ",
    "partition": "А-ПРЕГРАДНИ",
}


def _mm(value: float) -> float:
    return round(value * 1000.0, 3)


def write_plan_dxf(path: Path, today: date) -> None:
    """Write the typical floor as a DXF in millimetres (INSUNITS = mm)."""
    import ezdxf

    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4
    for name, color in DXF_LAYERS.items():
        doc.layers.add(name, color=color)

    window = doc.blocks.new(name="ПРОЗОРЕЦ")
    window.add_lwpolyline([(0, 0), (1000, 0), (1000, 300), (0, 300)], close=True, dxfattribs={"layer": "0"})
    window.add_line((0, 100), (1000, 100), dxfattribs={"layer": "0"})
    window.add_line((0, 200), (1000, 200), dxfattribs={"layer": "0"})
    door = doc.blocks.new(name="ВРАТА")
    door.add_line((0, 0), (0, 1000), dxfattribs={"layer": "0"})
    door.add_arc((0, 0), 1000, 0, 90, dxfattribs={"layer": "0"})

    msp = doc.modelspace()
    msp.add_lwpolyline(
        [(0, 0), (_mm(WIDTH), 0), (_mm(WIDTH), _mm(DEPTH)), (0, _mm(DEPTH))],
        close=True,
        dxfattribs={"layer": "А-КОНТУР"},
    )
    for wall in WALLS:
        msp.add_lwpolyline(
            [
                (_mm(wall.x0), _mm(wall.y0)),
                (_mm(wall.x1), _mm(wall.y0)),
                (_mm(wall.x1), _mm(wall.y1)),
                (_mm(wall.x0), _mm(wall.y1)),
            ],
            close=True,
            dxfattribs={"layer": WALL_LAYER[wall.kind]},
        )
    loop = external_centerline_loop()
    msp.add_lwpolyline([(_mm(x), _mm(y)) for x, y in loop[:-1]], close=True, dxfattribs={"layer": "А-ОСИ-СТЕНИ"})
    for wall in WALLS:
        if wall.kind == "external":
            continue
        (sx, sy), (ex, ey) = wall.centerline
        msp.add_line((_mm(sx), _mm(sy)), (_mm(ex), _mm(ey)), dxfattribs={"layer": "А-ОСИ-СТЕНИ"})

    for opening in OPENINGS:
        wall = WALLS_BY_KEY[opening.wall]
        scale = opening.width
        if opening.kind == "window":
            if wall.along_x:
                insert, rotation = (_mm(opening.start), _mm(wall.y0)), 0
            else:
                insert, rotation = (_mm(wall.x1), _mm(opening.start)), 90
            msp.add_blockref(
                "ПРОЗОРЕЦ",
                insert,
                dxfattribs={
                    "layer": "А-ПРОЗОРЦИ",
                    "xscale": scale,
                    "yscale": wall.thickness / 0.30,
                    "rotation": rotation,
                },
            )
            continue
        if wall.along_x:
            if opening.wall == "COR-S":
                insert, rotation = (_mm(opening.end), _mm(wall.y0)), 180
            else:
                insert, rotation = (_mm(opening.start), _mm(wall.y1)), 0
        else:
            insert, rotation = (_mm(wall.x1), _mm(opening.end)), 270
        msp.add_blockref(
            "ВРАТА",
            insert,
            dxfattribs={"layer": "А-ВРАТИ", "xscale": scale, "yscale": scale, "rotation": rotation},
        )

    for room in ROOMS:
        msp.add_lwpolyline([(_mm(x), _mm(y)) for x, y in room.polygon], close=True, dxfattribs={"layer": "А-ПОМЕЩЕНИЯ"})
        cx, cy = room.center
        msp.add_text(room.label, height=350, dxfattribs={"layer": "А-ТЕКСТ", "insert": (_mm(cx) - 500, _mm(cy) + 150)})
        msp.add_text(
            f"{_bg(room.area)} м²",
            height=250,
            dxfattribs={"layer": "А-ТЕКСТ", "insert": (_mm(cx) - 700, _mm(cy) - 350)},
        )

    for y, text in ((-1500, f"{round(WIDTH * 100)} cm"),):
        msp.add_line((0, y), (_mm(WIDTH), y), dxfattribs={"layer": "А-КОТИ"})
        msp.add_text(text, height=250, dxfattribs={"layer": "А-КОТИ", "insert": (_mm(WIDTH) / 2 - 600, y + 120)})
    msp.add_line((-1500, 0), (-1500, _mm(DEPTH)), dxfattribs={"layer": "А-КОТИ"})
    msp.add_text(
        f"{round(DEPTH * 100)} cm", height=250, dxfattribs={"layer": "А-КОТИ", "insert": (-2600, _mm(DEPTH) / 2)}
    )

    title = (
        "ДЕМО — ЖК „Витоша“, София (измислен учебен проект)",
        "А-101 Блок А — типов етаж, М 1:100, единици: mm",
        f"Издаден: {today.strftime('%d.%m.%Y')} · ДЕМО Архитекти",
    )
    for index, text in enumerate(title):
        msp.add_text(text, height=300, dxfattribs={"layer": "А-РАМКА", "insert": (0, -3000 - index * 500)})
    doc.saveas(path)


# ══ IFC2X3 (block A, six storeys) ═════════════════════════════════════════


def _step(text: str) -> str:
    """Encode a string for an ISO 10303-21 file (\\X2\\ for non-ASCII)."""
    out: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            out.append("\\X2\\" + "".join(f"{ord(ch):04X}" for ch in buffer) + "\\X0\\")
            buffer.clear()

    for ch in text:
        if 32 <= ord(ch) < 127:
            flush()
            if ch == "'":
                out.append("''")
            elif ch == "\\":
                out.append("\\\\")
            else:
                out.append(ch)
        else:
            buffer.append(ch)
    flush()
    return "'" + "".join(out) + "'"


_IFC_GUID_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"


def _ifc_guid(seed: str) -> str:
    """Deterministic 22-character IFC GlobalId from a seed string."""
    number = int.from_bytes(hashlib.sha1(seed.encode("utf-8")).digest()[:16], "big")
    chars = []
    for _ in range(22):
        chars.append(_IFC_GUID_CHARS[number % 64])
        number //= 64
    return "".join(reversed(chars))


def _f(value: float) -> str:
    text = f"{value:.4f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


@dataclass
class ModelElement:
    """One element of the block A model, in the shape the BIM hub stores."""

    guid: str
    ifc_type: str
    element_type: str
    name: str
    storey: str
    discipline: str
    material: str
    box: tuple[float, float, float, float, float, float]  # x0, y0, z0, x1, y1, z1
    quantities: dict[str, float]
    properties: dict[str, Any]
    kind: str  # slab | roof | wall:<kind> | window | entrance_door | core_door | interior_door
    along_x: bool = True
    #: The solid as axis-aligned boxes: one for a slab or a leaf, several for
    #: a wall with openings (the parts beside, under and over each opening).
    pieces: tuple[tuple[float, float, float, float, float, float], ...] = ()
    #: Openings cut through a wall, as (opening key, box); written as IFC voids.
    voids: tuple[tuple[str, tuple[float, float, float, float, float, float]], ...] = ()

    def __post_init__(self) -> None:
        if not self.pieces:
            self.pieces = (self.box,)


def storey_names() -> list[str]:
    return [f"Етаж {n}" for n in range(1, STOREYS + 1)] + ["Покрив"]


def model_elements(project_tag: str) -> list[ModelElement]:
    """Every element of block A, with geometry and base quantities."""
    elements: list[ModelElement] = []
    slab_area = round(WIDTH * DEPTH, 4)
    for level in range(STOREYS):
        storey = f"Етаж {level + 1}"
        z = level * FLOOR_HEIGHT
        elements.append(
            ModelElement(
                guid=_ifc_guid(f"{project_tag}:slab:{level}"),
                ifc_type="IFCSLAB",
                element_type="IfcSlab",
                name=f"Плоча на {storey.lower()} — C25/30, 20 cm",
                storey=storey,
                discipline="structural",
                material="Стоманобетон C25/30",
                box=(0.0, 0.0, z, WIDTH, DEPTH, z + SLAB),
                quantities={
                    "Length": WIDTH,
                    "Width": DEPTH,
                    "Depth": SLAB,
                    "Perimeter": round(2 * (WIDTH + DEPTH), 4),
                    "GrossArea": slab_area,
                    "NetArea": slab_area,
                    "GrossVolume": round(slab_area * SLAB, 4),
                    "NetVolume": round(slab_area * SLAB, 4),
                    "Area": slab_area,
                    "Volume": round(slab_area * SLAB, 4),
                },
                properties={"Reference": "ПЛ-20", "LoadBearing": True, "IsExternal": False, "FireRating": "REI 90"},
                kind="slab",
            )
        )
        for wall in WALLS:
            label, material, _ = MATERIALS[wall.kind]
            gross = round(wall.length * WALL_HEIGHT, 4)
            net = wall_net_side_area(wall)
            base = z + SLAB
            voids = tuple(
                (
                    opening.key,
                    _wall_box(
                        wall,
                        opening.start,
                        opening.end,
                        base + opening.sill,
                        base + opening.sill + opening.height,
                        inflate=0.01,
                    ),
                )
                for opening in openings_in(wall)
            )
            elements.append(
                ModelElement(
                    guid=_ifc_guid(f"{project_tag}:wall:{wall.key}:{level}"),
                    ifc_type="IFCWALL",
                    element_type="IfcWall",
                    name=f"{label} ({wall.key}, {storey.lower()})",
                    storey=storey,
                    discipline="structural" if wall.kind == "core" else "architecture",
                    material=material,
                    box=(wall.x0, wall.y0, z + SLAB, wall.x1, wall.y1, z + FLOOR_HEIGHT),
                    quantities={
                        "Length": wall.length,
                        "Width": wall.thickness,
                        "Height": WALL_HEIGHT,
                        "GrossSideArea": gross,
                        "NetSideArea": net,
                        "GrossVolume": round(gross * wall.thickness, 4),
                        "NetVolume": round(net * wall.thickness, 4),
                        "Area": net,
                        "Volume": round(net * wall.thickness, 4),
                    },
                    properties={
                        "Reference": WALL_REFERENCE[wall.kind],
                        "IsExternal": wall.kind == "external",
                        "LoadBearing": wall.kind == "core",
                        "FireRating": "REI 120" if wall.kind == "core" else "EI 60",
                    },
                    kind=f"wall:{wall.kind}",
                    along_x=wall.along_x,
                    pieces=wall_pieces(wall, base),
                    voids=voids,
                )
            )
        for opening in OPENINGS:
            wall = WALLS_BY_KEY[opening.wall]
            depth = LEAF_DEPTH[opening.kind]
            if wall.along_x:
                middle = (wall.y0 + wall.y1) / 2
                x0, y0, x1, y1 = opening.start, middle - depth / 2, opening.end, middle + depth / 2
            else:
                middle = (wall.x0 + wall.x1) / 2
                x0, y0, x1, y1 = middle - depth / 2, opening.start, middle + depth / 2, opening.end
            bottom = z + SLAB + opening.sill
            is_window = opening.kind == "window"
            name = {
                "window": f"PVC прозорец {int(opening.width * 100)}/{int(opening.height * 100)}",
                "entrance_door": "Входна врата за апартамент 100/210",
                "core_door": "Врата към стълбището 120/210, EI 60",
                "interior_door": "Интериорна врата 80/205",
            }[opening.kind]
            elements.append(
                ModelElement(
                    guid=_ifc_guid(f"{project_tag}:opening:{opening.key}:{level}"),
                    ifc_type="IFCWINDOW" if is_window else "IFCDOOR",
                    element_type="IfcWindow" if is_window else "IfcDoor",
                    name=f"{name} ({opening.key}, {storey.lower()})",
                    storey=storey,
                    discipline="architecture",
                    material="PVC профил, троен стъклопакет" if is_window else "Дърво / метал",
                    box=tuple(round(v, 4) for v in (x0, y0, bottom, x1, y1, bottom + opening.height)),
                    quantities={"Width": opening.width, "Height": opening.height, "Area": opening.area},
                    properties={
                        "Reference": opening_reference(opening),
                        "IsExternal": is_window,
                        "FireRating": "EI 60" if opening.kind == "core_door" else "",
                    },
                    kind=opening.kind,
                    along_x=WALLS_BY_KEY[opening.wall].along_x,
                )
            )
    roof_z = STOREYS * FLOOR_HEIGHT
    elements.append(
        ModelElement(
            guid=_ifc_guid(f"{project_tag}:roof"),
            ifc_type="IFCSLAB",
            element_type="IfcSlab",
            name="Покривна плоча — C25/30, 25 cm",
            storey="Покрив",
            discipline="structural",
            material="Стоманобетон C25/30",
            box=(0.0, 0.0, roof_z, WIDTH, DEPTH, roof_z + ROOF_SLAB),
            quantities={
                "Length": WIDTH,
                "Width": DEPTH,
                "Depth": ROOF_SLAB,
                "Perimeter": round(2 * (WIDTH + DEPTH), 4),
                "GrossArea": slab_area,
                "NetArea": slab_area,
                "GrossVolume": round(slab_area * ROOF_SLAB, 4),
                "NetVolume": round(slab_area * ROOF_SLAB, 4),
                "Area": slab_area,
                "Volume": round(slab_area * ROOF_SLAB, 4),
            },
            properties={"Reference": "ПЛ-25", "LoadBearing": True, "IsExternal": True, "FireRating": "REI 90"},
            kind="roof",
        )
    )
    return elements


def write_block_ifc(elements: list[ModelElement], today: date) -> str:
    """A valid IFC2X3 file: storeys, extruded bodies, base quantities, materials."""
    lines: list[str] = []
    counter = 0

    def add(entity: str) -> int:
        nonlocal counter
        counter += 1
        lines.append(f"#{counter}={entity};")
        return counter

    person = add("IFCPERSON($,'DEMO',$,$,$,$,$,$)")
    org = add(f"IFCORGANIZATION($,{_step('ДЕМО Архитекти')},$,$,$)")
    person_org = add(f"IFCPERSONANDORGANIZATION(#{person},#{org},$)")
    app = add(f"IFCAPPLICATION(#{org},'1.0',{_step('ДЕМО генератор на модели')},'DEMO')")
    stamp = int(datetime(today.year, today.month, today.day, tzinfo=UTC).timestamp())
    owner = add(f"IFCOWNERHISTORY(#{person_org},#{app},$,.ADDED.,$,$,$,{stamp})")
    origin = add("IFCCARTESIANPOINT((0.,0.,0.))")
    z_axis = add("IFCDIRECTION((0.,0.,1.))")
    x_axis = add("IFCDIRECTION((1.,0.,0.))")
    y_axis = add("IFCDIRECTION((0.,1.,0.))")
    world = add(f"IFCAXIS2PLACEMENT3D(#{origin},#{z_axis},#{x_axis})")
    north = add("IFCDIRECTION((0.,1.))")
    context = add(f"IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,#{world},#{north})")
    body_context = add(f"IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,#{context},$,.MODEL_VIEW.,$)")
    length_unit = add("IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)")
    area_unit = add("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)")
    volume_unit = add("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)")
    angle_unit = add("IFCSIUNIT(*,.PLANEANGLEUNIT.,$,.RADIAN.)")
    units = add(f"IFCUNITASSIGNMENT((#{length_unit},#{area_unit},#{volume_unit},#{angle_unit}))")
    project = add(
        f"IFCPROJECT('{_ifc_guid('project')}',#{owner},{_step('ДЕМО — ЖК „Витоша“, София')},"
        f"{_step('Измислен учебен проект')},$,$,$,(#{context}),#{units})"
    )
    site_place = add(f"IFCLOCALPLACEMENT($,#{world})")
    site = add(
        f"IFCSITE('{_ifc_guid('site')}',#{owner},{_step('Парцел — ЖК „Витоша“')},$,$,#{site_place},$,$,.ELEMENT.,$,$,$,$,$)"
    )
    building_place = add(f"IFCLOCALPLACEMENT(#{site_place},#{world})")
    building = add(
        f"IFCBUILDING('{_ifc_guid('building')}',#{owner},{_step('Блок А')},$,$,#{building_place},$,$,.ELEMENT.,$,$,$)"
    )
    storey_ids: dict[str, tuple[int, int, float]] = {}
    for index, name in enumerate(storey_names()):
        elevation = index * FLOOR_HEIGHT
        point = add(f"IFCCARTESIANPOINT((0.,0.,{_f(elevation)}))")
        axis = add(f"IFCAXIS2PLACEMENT3D(#{point},#{z_axis},#{x_axis})")
        place = add(f"IFCLOCALPLACEMENT(#{building_place},#{axis})")
        storey = add(
            f"IFCBUILDINGSTOREY('{_ifc_guid('storey:' + name)}',#{owner},{_step(name)},$,$,#{place},$,$,.ELEMENT.,{_f(elevation)})"
        )
        storey_ids[name] = (storey, place, elevation)

    contained: dict[str, list[int]] = {name: [] for name in storey_names()}
    by_material: dict[str, list[int]] = {}
    openings_by_key: dict[tuple[str, str], int] = {}

    def body(box, along_x: bool, storey_place: int, elevation: float) -> tuple[int, int]:
        """Local placement and product shape for an axis-aligned box."""
        x0, y0, z0, x1, y1, z1 = box
        dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
        if along_x:
            location = (x0, y0, z0 - elevation)
            ref, length, thickness = x_axis, dx, dy
        else:
            # Local x runs north along the wall, local y points west.
            location = (x1, y0, z0 - elevation)
            ref, length, thickness = y_axis, dy, dx
        point = add(f"IFCCARTESIANPOINT(({_f(location[0])},{_f(location[1])},{_f(location[2])}))")
        axis = add(f"IFCAXIS2PLACEMENT3D(#{point},#{z_axis},#{ref})")
        place = add(f"IFCLOCALPLACEMENT(#{storey_place},#{axis})")
        centre = add(f"IFCCARTESIANPOINT(({_f(length / 2)},{_f(thickness / 2)}))")
        profile_axis = add(f"IFCAXIS2PLACEMENT2D(#{centre},$)")
        profile = add(f"IFCRECTANGLEPROFILEDEF(.AREA.,$,#{profile_axis},{_f(length)},{_f(thickness)})")
        solid = add(f"IFCEXTRUDEDAREASOLID(#{profile},#{world},#{z_axis},{_f(dz)})")
        shape = add(f"IFCSHAPEREPRESENTATION(#{body_context},'Body','SweptSolid',(#{solid}))")
        definition = add(f"IFCPRODUCTDEFINITIONSHAPE($,$,(#{shape}))")
        return place, definition

    for element in elements:
        storey, storey_place, elevation = storey_ids[element.storey]
        along = element.along_x or element.kind in ("slab", "roof")
        place, definition = body(element.box, along, storey_place, elevation)
        name = _step(element.name)
        if element.ifc_type == "IFCSLAB":
            kind = ".ROOF." if element.kind == "roof" else ".FLOOR."
            entity = add(f"IFCSLAB('{element.guid}',#{owner},{name},$,$,#{place},#{definition},$,{kind})")
        elif element.ifc_type == "IFCWALL":
            entity = add(f"IFCWALL('{element.guid}',#{owner},{name},$,$,#{place},#{definition},$)")
            for key, box in element.voids:
                void_place, void_definition = body(box, element.along_x, storey_place, elevation)
                opening = add(
                    f"IFCOPENINGELEMENT('{_ifc_guid(element.guid + ':void:' + key)}',#{owner},"
                    f"{_step('Отвор ' + key)},$,'Opening',#{void_place},#{void_definition},$)"
                )
                add(
                    f"IFCRELVOIDSELEMENT('{_ifc_guid(element.guid + ':voids:' + key)}',#{owner},$,$,#{entity},#{opening})"
                )
                openings_by_key[(element.storey, key)] = opening
        else:
            height, width = element.quantities["Height"], element.quantities["Width"]
            entity = add(
                f"{element.ifc_type}('{element.guid}',#{owner},{name},$,$,#{place},#{definition},$,{_f(height)},{_f(width)})"
            )
            key = element.name.rsplit("(", 1)[-1].split(",", 1)[0]
            opening = openings_by_key.get((element.storey, key))
            if opening is not None:
                add(f"IFCRELFILLSELEMENT('{_ifc_guid(element.guid + ':fills')}',#{owner},$,$,#{opening},#{entity})")
        quantity_ids = []
        for key, value in element.quantities.items():
            if key in ("Area", "Volume") and element.ifc_type in ("IFCWALL", "IFCSLAB"):
                continue
            if key.endswith("Volume"):
                quantity_ids.append(add(f"IFCQUANTITYVOLUME('{key}',$,$,{_f(value)})"))
            elif key.endswith("Area"):
                quantity_ids.append(add(f"IFCQUANTITYAREA('{key}',$,$,{_f(value)})"))
            else:
                quantity_ids.append(add(f"IFCQUANTITYLENGTH('{key}',$,$,{_f(value)})"))
        if element.ifc_type in ("IFCWALL", "IFCSLAB"):
            quantity_ids.append(add(f"IFCQUANTITYAREA('Area',$,$,{_f(element.quantities['Area'])})"))
            quantity_ids.append(add(f"IFCQUANTITYVOLUME('Volume',$,$,{_f(element.quantities['Volume'])})"))
        refs = ",".join(f"#{q}" for q in quantity_ids)
        quantities = add(
            f"IFCELEMENTQUANTITY('{_ifc_guid(element.guid + ':qto')}',#{owner},'BaseQuantities',$,$,({refs}))"
        )
        add(f"IFCRELDEFINESBYPROPERTIES('{_ifc_guid(element.guid + ':qrel')}',#{owner},$,$,(#{entity}),#{quantities})")
        pset_name = {
            "IFCWALL": "Pset_WallCommon",
            "IFCSLAB": "Pset_SlabCommon",
            "IFCWINDOW": "Pset_WindowCommon",
            "IFCDOOR": "Pset_DoorCommon",
        }[element.ifc_type]
        props = []
        for key, value in element.properties.items():
            if isinstance(value, bool):
                props.append(add(f"IFCPROPERTYSINGLEVALUE('{key}',$,IFCBOOLEAN(.{'T' if value else 'F'}.),$)"))
            elif key == "Reference" and value:
                props.append(add(f"IFCPROPERTYSINGLEVALUE('{key}',$,IFCIDENTIFIER({_step(str(value))}),$)"))
            elif isinstance(value, str) and value:
                props.append(add(f"IFCPROPERTYSINGLEVALUE('{key}',$,IFCLABEL({_step(value)}),$)"))
        if props:
            pset = add(
                f"IFCPROPERTYSET('{_ifc_guid(element.guid + ':pset')}',#{owner},'{pset_name}',$,"
                f"({','.join(f'#{p}' for p in props)}))"
            )
            add(f"IFCRELDEFINESBYPROPERTIES('{_ifc_guid(element.guid + ':prel')}',#{owner},$,$,(#{entity}),#{pset})")
        contained[element.storey].append(entity)
        by_material.setdefault(element.material, []).append(entity)

    for material, entities in by_material.items():
        material_id = add(f"IFCMATERIAL({_step(material)})")
        refs = ",".join(f"#{e}" for e in entities)
        add(f"IFCRELASSOCIATESMATERIAL('{_ifc_guid('material:' + material)}',#{owner},$,$,({refs}),#{material_id})")
    for name, entities in contained.items():
        if entities:
            refs = ",".join(f"#{e}" for e in entities)
            add(
                f"IFCRELCONTAINEDINSPATIALSTRUCTURE('{_ifc_guid('contained:' + name)}',#{owner},$,$,({refs}),#{storey_ids[name][0]})"
            )
    add(f"IFCRELAGGREGATES('{_ifc_guid('agg:project')}',#{owner},$,$,#{project},(#{site}))")
    add(f"IFCRELAGGREGATES('{_ifc_guid('agg:site')}',#{owner},$,$,#{site},(#{building}))")
    storeys = ",".join(f"#{storey_ids[name][0]}" for name in storey_names())
    add(f"IFCRELAGGREGATES('{_ifc_guid('agg:building')}',#{owner},$,$,#{building},({storeys}))")

    header = [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('ViewDefinition [CoordinationView]'),'2;1');",
        f"FILE_NAME({_step(IFC_NAME)},'{today.isoformat()}T09:00:00',('DEMO'),({_step('ДЕМО Архитекти')}),'DEMO','DEMO','');",
        "FILE_SCHEMA(('IFC2X3'));",
        "ENDSEC;",
        "DATA;",
    ]
    return "\n".join([*header, *lines, "ENDSEC;", "END-ISO-10303-21;", ""])


def write_model_geometry(elements: list[ModelElement], path: Path) -> dict[str, dict[str, float]]:
    """COLLADA for the 3D viewer: every element as its true solid.

    Written the way the BIM hub's own box writer writes geometry (Z up, one
    node per element, named by the element's GlobalId, which is how the viewer
    pairs a mesh with its element row), except that a wall is the union of the
    parts around its openings, so windows and doors show through the façade.
    Returns the model's bounding box in the hub's ``{"min", "max"}`` shape.
    """
    import xml.etree.ElementTree as ET

    root = ET.Element("COLLADA", xmlns="http://www.collada.org/2005/11/COLLADASchema", version="1.4.1")
    asset = ET.SubElement(root, "asset")
    ET.SubElement(asset, "unit", name="meter", meter="1")
    ET.SubElement(asset, "up_axis").text = "Z_UP"
    geometries = ET.SubElement(root, "library_geometries")
    scenes = ET.SubElement(root, "library_visual_scenes")
    scene = ET.SubElement(scenes, "visual_scene", id="Scene", name="Scene")
    lo = [math.inf, math.inf, math.inf]
    hi = [-math.inf, -math.inf, -math.inf]
    faces = (0, 1, 2, 0, 2, 3, 4, 6, 5, 4, 7, 6, 0, 4, 5, 0, 5, 1, 2, 6, 7, 2, 7, 3, 0, 3, 7, 0, 7, 4, 1, 5, 6, 1, 6, 2)
    for index, element in enumerate(elements):
        ox, oy, oz = element.box[:3]
        for axis in range(3):
            lo[axis] = min(lo[axis], element.box[axis])
            hi[axis] = max(hi[axis], element.box[axis + 3])
        vertices: list[str] = []
        triangles: list[str] = []
        for number, (x0, y0, z0, x1, y1, z1) in enumerate(element.pieces):
            x0, x1, y0, y1, z0, z1 = x0 - ox, x1 - ox, y0 - oy, y1 - oy, z0 - oz, z1 - oz
            corners = (
                (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
            )  # fmt: skip
            vertices.extend(f"{x:.4f} {y:.4f} {z:.4f}" for x, y, z in corners)
            triangles.extend(str(number * 8 + face) for face in faces)
        gid = f"g{index}"
        geometry = ET.SubElement(geometries, "geometry", id=gid, name=element.name)
        mesh = ET.SubElement(geometry, "mesh")
        source = ET.SubElement(mesh, "source", id=f"{gid}-p")
        count = len(vertices)
        array = ET.SubElement(source, "float_array", id=f"{gid}-pa", count=str(count * 3))
        array.text = " ".join(vertices)
        technique = ET.SubElement(source, "technique_common")
        accessor = ET.SubElement(technique, "accessor", source=f"#{gid}-pa", count=str(count), stride="3")
        for axis in "XYZ":
            ET.SubElement(accessor, "param", name=axis, type="float")
        verts = ET.SubElement(mesh, "vertices", id=f"{gid}-v")
        ET.SubElement(verts, "input", semantic="POSITION", source=f"#{gid}-p")
        tris = ET.SubElement(mesh, "triangles", count=str(len(triangles) // 3))
        ET.SubElement(tris, "input", semantic="VERTEX", source=f"#{gid}-v", offset="0")
        ET.SubElement(tris, "p").text = " ".join(triangles)
        node = ET.SubElement(scene, "node", id=element.guid, name=element.guid)
        ET.SubElement(node, "matrix", sid="transform").text = f"1 0 0 {ox:.4f} 0 1 0 {oy:.4f} 0 0 1 {oz:.4f} 0 0 0 1"
        ET.SubElement(node, "instance_geometry", url=f"#{gid}")
    ET.SubElement(ET.SubElement(root, "scene"), "instance_visual_scene", url="#Scene")
    tree = ET.ElementTree(root)
    ET.indent(tree, space=" ")
    tree.write(str(path), xml_declaration=True, encoding="utf-8")
    return {
        "min": {"x": lo[0], "y": lo[1], "z": lo[2]},
        "max": {"x": hi[0], "y": hi[1], "z": hi[2]},
    }


def write_model_glb(elements: list[ModelElement]) -> bytes:
    """The same solids as a binary glTF, the format the converter delivers.

    Coordinates stay Z-up, as the converter writes them (the viewer turns a GLB
    upright itself), each element is one node named by its GlobalId, and the
    BOQ's linked-geometry preview, which reads GLB only, can show it too.
    """
    import struct

    faces = (
        ((0, 0, -1), (0, 3, 2, 1)),
        ((0, 0, 1), (4, 5, 6, 7)),
        ((0, -1, 0), (0, 1, 5, 4)),
        ((1, 0, 0), (1, 2, 6, 5)),
        ((0, 1, 0), (2, 3, 7, 6)),
        ((-1, 0, 0), (3, 0, 4, 7)),
    )
    positions = bytearray()
    normals = bytearray()
    indices = bytearray()
    accessors: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = []
    for index, element in enumerate(elements):
        ox, oy, oz = element.box[:3]
        position_offset, index_offset = len(positions), len(indices)
        count = 0
        lo = [math.inf] * 3
        hi = [-math.inf] * 3
        triangle_indices: list[int] = []
        for x0, y0, z0, x1, y1, z1 in element.pieces:
            corners = (
                (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
            )  # fmt: skip
            for normal, quad in faces:
                base = count
                for corner in quad:
                    point = (corners[corner][0] - ox, corners[corner][1] - oy, corners[corner][2] - oz)
                    positions += struct.pack("<3f", *point)
                    normals += struct.pack("<3f", *normal)
                    for axis in range(3):
                        lo[axis] = min(lo[axis], point[axis])
                        hi[axis] = max(hi[axis], point[axis])
                    count += 1
                triangle_indices += [base, base + 1, base + 2, base, base + 2, base + 3]
        indices += struct.pack(f"<{len(triangle_indices)}I", *triangle_indices)
        first = len(accessors)
        accessors += [
            {"bufferView": 0, "byteOffset": position_offset, "componentType": 5126, "count": count, "type": "VEC3",
             "min": [round(v, 5) for v in lo], "max": [round(v, 5) for v in hi]},
            {"bufferView": 1, "byteOffset": position_offset, "componentType": 5126, "count": count, "type": "VEC3"},
            {"bufferView": 2, "byteOffset": index_offset, "componentType": 5125, "count": len(triangle_indices),
             "type": "SCALAR"},
        ]  # fmt: skip
        meshes.append(
            {
                "name": element.name,
                "primitives": [
                    {"attributes": {"POSITION": first, "NORMAL": first + 1}, "indices": first + 2, "material": 0}
                ],
            }
        )
        nodes.append({"name": element.guid, "mesh": index, "translation": [ox, oy, oz]})
    binary = bytes(positions) + bytes(normals) + bytes(indices)
    document = {
        "asset": {"version": "2.0", "generator": "PM Control — Bulgarian demo"},
        "scene": 0,
        "scenes": [{"name": "Блок А", "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": [
            {
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.8, 0.8, 0.8, 1.0],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.9,
                }
            }
        ],
        "accessors": accessors,
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(positions), "target": 34962},
            {"buffer": 0, "byteOffset": len(positions), "byteLength": len(normals), "target": 34962},
            {"buffer": 0, "byteOffset": len(positions) + len(normals), "byteLength": len(indices), "target": 34963},
        ],
        "buffers": [{"byteLength": len(binary)}],
    }
    payload = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    binary += b"\0" * (-len(binary) % 4)
    total = 12 + 8 + len(payload) + 8 + len(binary)
    return (
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<I4s", len(payload), b"JSON")
        + payload
        + struct.pack("<I4s", len(binary), b"BIN\0")
        + binary
    )


_PSET = {
    "IFCWALL": "pset_wallcommon",
    "IFCSLAB": "pset_slabcommon",
    "IFCWINDOW": "pset_windowcommon",
    "IFCDOOR": "pset_doorcommon",
}
_DIRECT_QUANTITIES = ("Length", "Width", "Height", "Area", "Volume")


def element_row_values(element: ModelElement) -> dict[str, Any]:
    """The column values of a ``BIMElement`` row for one model element.

    Properties are keyed the way the DDC converter keys them on an IFC import
    (``[pset_wallcommon] reference``, values as text), so the quantity rules
    seeded with the model also select the same elements when this IFC is
    uploaded and converted again.
    """
    x0, y0, z0, x1, y1, z1 = element.box
    pset = _PSET[element.ifc_type]
    properties: dict[str, Any] = {"level": element.storey, "building": "Блок А"}
    for key, value in element.properties.items():
        if value == "" or value is None:
            continue
        properties[f"[{pset}] {key.lower()}"] = str(value)
    for key, value in element.quantities.items():
        if key not in _DIRECT_QUANTITIES:
            properties[f"[basequantities] {key.lower()}"] = str(value)
    properties["category"] = element.element_type
    properties["material"] = element.material
    return {
        "stable_id": element.guid,
        "element_type": element.element_type,
        "name": element.name,
        "storey": element.storey,
        "discipline": element.discipline,
        "properties": properties,
        "quantities": dict(element.quantities),
        "geometry_hash": hashlib.sha1(json.dumps([round(v, 3) for v in element.box]).encode()).hexdigest()[:16],
        "bounding_box": {"min_x": x0, "min_y": y0, "min_z": z0, "max_x": x1, "max_y": y1, "max_z": z1},
        "mesh_ref": element.guid,
    }


def polyline_length(points: list[tuple[float, float]]) -> float:
    return sum(math.dist(points[i], points[i + 1]) for i in range(len(points) - 1))


# ══ Installing into the complete demo ═════════════════════════════════════


class _FileLedger:
    """Files written for the demo, removed again if the rows roll back.

    The files belong to the transaction or savepoint open when the ledger is
    created, and to every one enclosing it: the module group's savepoint is
    released long before the request commits, so a rollback of any of them
    takes the files with it. Nothing is removed once the outermost commits.
    """

    def __init__(self, session: Any) -> None:
        from sqlalchemy import event

        self.files: list[Path] = []
        self.dirs: list[Path] = []
        self.keys: list[tuple[Any, str]] = []
        sync_session = session.sync_session
        chain = []
        current = sync_session.get_nested_transaction() or sync_session.get_transaction()
        while current is not None:
            chain.append(current)
            current = current.parent
        root = chain[-1] if chain else None
        committed = False

        @event.listens_for(sync_session, "after_commit")
        def mark_committed(current_session: Any) -> None:
            nonlocal committed
            current = current_session.get_nested_transaction() or current_session.get_transaction()
            if current is root:
                committed = True

        @event.listens_for(sync_session, "after_soft_rollback")
        def cleanup_rolled_back_files(_current_session: Any, previous_transaction: Any) -> None:
            if not committed and any(previous_transaction is transaction for transaction in chain):
                self.cleanup()

    def directory(self, path: Path) -> Path:
        """Create ``path`` (and parents), remembering each directory it made."""
        missing = []
        current = path
        while not current.exists():
            missing.append(current)
            current = current.parent
        path.mkdir(parents=True, exist_ok=True)
        self.dirs.extend(missing)
        return path

    def write(self, path: Path, content: bytes) -> Path:
        self.directory(path.parent)
        self.files.append(path)
        path.write_bytes(content)
        return path

    def track(self, *paths: Path) -> None:
        self.files.extend(paths)

    async def put(self, backend: Any, key: str, content: bytes) -> str:
        self.keys.append((backend, key))
        local = backend.local_path(key)
        if local is not None:
            missing = []
            current = Path(local).parent
            while not current.exists():
                missing.append(current)
                current = current.parent
            self.dirs.extend(missing)
        await backend.put(key, content)
        return key

    def cleanup(self) -> None:
        import asyncio

        for path in self.files:
            path.unlink(missing_ok=True)
        for backend, key in self.keys:
            local = backend.local_path(key)
            if local is not None:
                Path(local).unlink(missing_ok=True)
                continue
            try:
                asyncio.get_running_loop().create_task(backend.delete(key))
            except RuntimeError:
                logger.warning("Bulgarian demo drawings: could not remove %s after a rollback", key)
        for directory in sorted(set(self.dirs), key=lambda d: len(d.parts), reverse=True):
            try:
                directory.rmdir()
            except OSError:
                pass


def _ring_perimeter(points: list[tuple[float, float]]) -> float:
    ring = points if points[0] == points[-1] else [*points, points[0]]
    return polyline_length(ring)


def _insert_centre(entity: dict[str, Any], size: tuple[float, float]) -> dict[str, float]:
    """Plan centre of a block reference whose block spans ``size`` (block units)."""
    data = entity["geometry_data"]
    sx, sy = data.get("x_scale", 1.0), data.get("y_scale", 1.0)
    local_x, local_y = size[0] / 2 * sx, size[1] / 2 * sy
    angle = data.get("rotation", 0.0)
    dx = local_x * math.cos(angle) - local_y * math.sin(angle)
    dy = local_x * math.sin(angle) + local_y * math.cos(angle)
    return {"x": round(data["insert"]["x"] + dx, 3), "y": round(data["insert"]["y"] + dy, 3)}


def _ring(entity: dict[str, Any]) -> list[dict[str, float]]:
    return [{"x": p["x"], "y": p["y"]} for p in entity["geometry_data"]["points"]]


def _shoelace(points: list[dict[str, float]]) -> float:
    area = 0.0
    for a, b in zip(points, points[1:] + points[:1], strict=True):
        area += a["x"] * b["y"] - b["x"] * a["y"]
    return abs(area) / 2


def _plan_length(points: list[dict[str, float]], closed: bool) -> float:
    ring = points + points[:1] if closed else points
    return sum(math.dist((a["x"], a["y"]), (b["x"], b["y"])) for a, b in zip(ring, ring[1:], strict=False))


async def install_drawings(ctx: Any) -> dict[str, Any]:
    """Store the three files and everything taken off them in one demo project."""
    import asyncio
    import tempfile

    from app.core.storage import get_storage_backend
    from app.modules.bim_hub import file_storage as bim_storage
    from app.modules.bim_hub.models import BIMElement, BIMModel, BIMQuantityMap, BOQElementLink
    from app.modules.boq.models import BOQ, Position
    from app.modules.documents.models import Document
    from app.modules.dwg_takeoff.models import DwgAnnotation, DwgDrawing, DwgDrawingVersion
    from app.modules.dwg_takeoff.service import _get_entities_dir, _get_upload_dir, _process_dxf_sync
    from app.modules.takeoff.models import TakeoffDocument, TakeoffMeasurement
    from app.modules.takeoff.service import _takeoff_documents_dir, recompute_measurement_value

    session = ctx.session
    project = ctx.project
    owner = str(ctx.owner_id)
    ledger = _FileLedger(session)
    elements = model_elements(project.id.hex)

    with tempfile.TemporaryDirectory(prefix="bg-demo-drawings-") as scratch:
        scratch_dir = Path(scratch)
        pdf_bytes = render_plan_pdf(ctx.today)
        dxf_scratch = scratch_dir / "plan.dxf"
        await asyncio.to_thread(write_plan_dxf, dxf_scratch, ctx.today)
        dxf_bytes = dxf_scratch.read_bytes()
        ifc_bytes = write_block_ifc(elements, ctx.today).encode("utf-8")
        dae_scratch = scratch_dir / "geometry.dae"
        model_bbox = await asyncio.to_thread(write_model_geometry, elements, dae_scratch)
        dae_bytes = dae_scratch.read_bytes()
    glb_bytes = await asyncio.to_thread(write_model_glb, elements)

    # ── The quantity bill ────────────────────────────────────────────────
    # A quantity survey taken off the design drawings precedes the priced
    # КСС, and screens that open "the newest bill" must keep opening the
    # priced one, so the survey is dated before it.
    prepared = min(ctx.dt(-300), ctx.boq.created_at - timedelta(days=1))
    survey = ctx.add(
        BOQ,
        name="ДЕМО — Количествена сметка от чертежи и BIM модел, блок А",
        description=(
            "Измислен учебен пример: количествата са взети от чертеж А-101 (PDF и DXF) и от IFC модела на "
            "блок А. Всеки ред води до измерването, анотацията или елементите, от които идва количеството. "
            "Цените са нула — остойностяването е в КСС за строителството."
        ),
        status="draft",
        base_date=ctx.day(-300),
        created_at=prepared,
        updated_at=prepared,
    )
    await session.flush()
    sections: dict[str, Any] = {}
    lines: dict[str, list[Any]] = {"pdf": [], "dwg": [], "bim": []}
    for index, (key, title) in enumerate(
        (
            ("pdf", "От PDF чертеж А-101 — типов етаж (измерване на PDF)"),
            ("dwg", "От DXF чертеж А-101 — типов етаж (DWG/DXF измерване)"),
            ("bim", "От BIM модела на блок А — 6 етажа и покрив (IFC)"),
        ),
        1,
    ):
        sections[key] = ctx.add(
            Position,
            boq_id=survey.id,
            ordinal=f"{index:02}",
            description=title,
            unit="",
            quantity="0",
            unit_rate="0",
            total="0",
            source="manual",
            sort_order=index * 100,
        )
    await session.flush()

    def add_line(key: str, description: str, unit: str, quantity: Decimal, source: str, **extra: Any) -> Any:
        section = sections[key]
        number = len(lines[key]) + 1
        line = ctx.add(
            Position,
            boq_id=survey.id,
            parent_id=section.id,
            ordinal=f"{section.ordinal}.{number:02}",
            description=description,
            unit=unit,
            quantity=f"{quantity:.3f}",
            unit_rate="0",
            total="0",
            source=source,
            validation_status="pending",
            sort_order=section.sort_order + number,
            **extra,
        )
        lines[key].append(line)
        return line

    # ── PDF takeoff ──────────────────────────────────────────────────────
    takeoff_id = uuid.uuid4()
    takeoff_pdf = ledger.write(_takeoff_documents_dir() / f"{takeoff_id}.pdf", pdf_bytes)
    page_data: list[dict[str, Any]] = [{"page": 1, "text": "", "tables": []}]
    try:
        from app.modules.takeoff.service import _parse_pdf_in_process

        parsed_pdf = await asyncio.to_thread(_parse_pdf_in_process, takeoff_pdf, filename=PDF_NAME, max_pages=5)
        if parsed_pdf is not None and parsed_pdf[1]:
            page_data = parsed_pdf[1]
    except Exception:  # noqa: BLE001 - the text layer is a convenience, the drawing is not
        logger.warning("Bulgarian demo drawings: could not read the PDF text layer", exc_info=True)
    takeoff = ctx.add(
        TakeoffDocument,
        id=takeoff_id,
        filename=PDF_NAME,
        pages=1,
        size_bytes=len(pdf_bytes),
        content_type="application/pdf",
        status="analyzed",
        owner_id=ctx.owner_id,
        file_path=str(takeoff_pdf),
        extracted_text="\n\n".join(p.get("text", "") for p in page_data if p.get("text")),
        page_data=page_data,
        analysis={
            "summary": "ДЕМО — архитектурен план на типов етаж на блок А, М 1:100.",
            "trades": ["flooring", "facade", "windows", "doors"],
        },
        page_scales={
            "defaultScale": {"pixelsPerUnit": PT_PER_M, "unitLabel": "m"},
            "byPage": {"1": {"pixelsPerUnit": PT_PER_M, "unitLabel": "m"}},
        },
        created_at=ctx.dt(-40),
        metadata_=ctx.meta(scale="1:100", sheet="А-101"),
    )
    await session.flush()
    rooms = {room.key: room for room in ROOMS}
    windows = [o for o in OPENINGS if o.kind == "window"]
    entrances = [o for o in OPENINGS if o.kind == "entrance_door"]
    pdf_specs = [
        ("area", "Настилки", "#22C55E", f"{rooms[k].name} — площ", rooms[k].polygon, "m2", None, None,
         f"Ламиниран паркет — {rooms[k].label.lower()} (типов етаж)", "м²")
        for k in ("A1", "A2", "A3", "A4")
    ] + [
        ("area", "Настилки", "#84CC16", "Етажен коридор — площ", rooms["CO"].polygon, "m2", None, None,
         "Гранитогрес — етажен коридор (типов етаж)", "м²"),
        ("polyline", "Фасада", "#3B82F6", "Външен периметър × височина на етажа 3,00 м", facade_perimeter(), "m",
         Decimal("3.000000"), None, "Фасадна топлоизолация EPS 10 cm — брутна площ на етажа", "м²"),
        ("count", "Дограма", "#EF4444", "PVC прозорци на етажа", [opening_center(o) for o in windows], "pcs", None,
         len(windows), "PVC прозорци с троен стъклопакет — доставка и монтаж", "бр."),
        ("count", "Врати", "#F97316", "Входни врати за апартаменти", [opening_center(o) for o in entrances], "pcs",
         None, len(entrances), "Входни врати за апартаменти 100/210", "бр."),
    ]  # fmt: skip
    measurements = []
    for mtype, group, color, annotation, plan_points, unit, depth, count, description, bill_unit in pdf_specs:
        points = viewer_points(plan_points)
        value = recompute_measurement_value(
            measurement_type=mtype,
            points=points,
            scale_pixels_per_unit=PT_PER_M,
            count_value=count,
            client_value=None,
        )
        measured = Decimal(str(round(value, 6)))
        volume = (measured * depth).quantize(Decimal("0.000001")) if depth is not None else None
        perimeter = Decimal(str(round(_ring_perimeter(plan_points), 6))) if mtype == "area" else None
        quantity = _q2(volume if volume is not None else measured)
        measurement = ctx.add(
            TakeoffMeasurement,
            document_id=str(takeoff.id),
            page=1,
            type=mtype,
            group_name=group,
            group_color=color,
            annotation=annotation,
            points=points,
            measurement_value=measured,
            measurement_unit=unit,
            depth=depth,
            volume=volume,
            perimeter=perimeter,
            count_value=count,
            scale_pixels_per_unit=PT_PER_M,
            scale_source="preset",
            source="manual",
            review_status="approved",
            created_by=owner,
        )
        await session.flush()
        line = add_line(
            "pdf",
            description,
            bill_unit,
            quantity,
            "takeoff",
            metadata_=ctx.meta(
                pdf_measurement_source=f"Takeoff: {annotation} (page 1)",
                pdf_measurement_id=str(measurement.id),
                pdf_page=1,
                pdf_document_id=PDF_NAME,
                pdf_takeoff_document_id=str(takeoff.id),
                pdf_measurement_type=mtype,
                pdf_measurement_value=float(quantity),
                pdf_measurement_unit="m2" if mtype == "area" or depth is not None else unit,
            ),
        )
        await session.flush()
        measurement.linked_boq_position_id = str(line.id)
        measurement.metadata_ = {
            **measurement.metadata_,
            "linked_boq_id": str(survey.id),
            "linked_position_ordinal": line.ordinal,
            "linked_position_label": line.description,
        }
        measurements.append(measurement)

    # ── DWG / DXF takeoff ────────────────────────────────────────────────
    drawing_id = uuid.uuid4()
    dxf_path = ledger.write(Path(_get_upload_dir()) / f"{drawing_id}.dxf", dxf_bytes)
    entities_key = f"{drawing_id}/entities.json"
    thumbnail_key = f"{drawing_id}/thumbnail.svg"
    from app.modules.dwg_takeoff.service import _dwg_data_base

    entities_path = Path(_get_entities_dir()) / entities_key
    thumbnail_path = Path(_dwg_data_base()) / "dwg_thumbnails" / thumbnail_key
    ledger.directory(entities_path.parent)
    ledger.directory(thumbnail_path.parent)
    ledger.track(entities_path, thumbnail_path)
    parsed = await asyncio.to_thread(_process_dxf_sync, str(dxf_path), entities_key, thumbnail_key)
    drawing = ctx.add(
        DwgDrawing,
        id=drawing_id,
        name="А-101 Блок А — типов етаж",
        filename=DXF_NAME,
        file_format="dxf",
        file_path=str(dxf_path),
        size_bytes=len(dxf_bytes),
        status="ready",
        discipline="architecture",
        sheet_number="А-101",
        thumbnail_key=thumbnail_key,
        created_by=owner,
        created_at=ctx.dt(-40),
        metadata_=ctx.meta(element_count=int(parsed["entity_count"]), units="mm"),
    )
    await session.flush()
    version = ctx.add(
        DwgDrawingVersion,
        drawing_id=drawing.id,
        version_number=1,
        layers=parsed["layers"],
        entities_key=entities_key,
        entity_count=int(parsed["entity_count"]),
        extents=parsed["extents"],
        units=parsed.get("units", "mm"),
        status="ready",
    )
    await session.flush()

    # Every annotation is read back off the parsed drawing: its geometry is
    # the entity's own coordinates (millimetres). Values are stored the way
    # the viewer stores them, in drawing units, and scaled to metres by the
    # drawing's units when shown.
    raw = list(enumerate(parsed["entities"]))

    def entity(layer: str, kind: str, predicate=lambda _e: True) -> tuple[int, dict[str, Any]]:
        for index, item in raw:
            if (
                item.get("layer") == layer
                and item.get("entity_type") == kind
                and not item.get("block")
                and predicate(item)
            ):
                return index, item
        raise LookupError(f"no {kind} on {layer}")

    m2 = Decimal("0.000001")
    contour_index, contour = entity("А-КОНТУР", "LWPOLYLINE")
    axis_index, axis = entity("А-ОСИ-СТЕНИ", "LWPOLYLINE", lambda e: e["geometry_data"].get("closed"))
    a4 = rooms["A4"]
    room_index, room = entity(
        "А-ПОМЕЩЕНИЯ", "LWPOLYLINE", lambda e: e["geometry_data"]["points"][0] == {"x": _mm(a4.x0), "y": _mm(a4.y0)}
    )
    window_inserts = [(i, e) for i, e in raw if e.get("layer") == "А-ПРОЗОРЦИ" and e.get("entity_type") == "INSERT"]
    door_inserts = [
        (i, e)
        for i, e in raw
        if e.get("layer") == "А-ВРАТИ"
        and e.get("entity_type") == "INSERT"
        and abs(e["geometry_data"].get("x_scale", 1.0) - 0.8) < 1e-6
    ]
    dwg_specs = [
        ("area", contour_index, contour, _ring(contour), "Покрив — площ по външния контур (А-КОНТУР)", "#22c55e",
         "Хидроизолация на плосък покрив — площ по външния контур", "м²"),
        ("polyline", axis_index, axis, _ring(axis) + _ring(axis)[:1], "Ос на външните стени (А-ОСИ-СТЕНИ)",
         "#3b82f6", "Стоманобетонен пояс по външните стени — дължина по оста, типов етаж", "м"),
        ("area", room_index, room, _ring(room), "Ап. 4 — таван (А-ПОМЕЩЕНИЯ)", "#a855f7",
         "Шпакловка и боядисване на таван — ап. 4 (типов етаж)", "м²"),
    ]  # fmt: skip
    for mtype, index, item, points, text, color, description, bill_unit in dwg_specs:
        if mtype == "area":
            raw_value = _shoelace(points)
            quantity = _q2(Decimal(str(raw_value)) * m2)
            unit = "m²"
        else:
            raw_value = _plan_length(points, closed=False)
            quantity = _q2(Decimal(str(raw_value)) / 1000)
            unit = "m"
        annotation = ctx.add(
            DwgAnnotation,
            drawing_id=drawing.id,
            drawing_version_id=version.id,
            annotation_type=mtype,
            geometry={"points": points},
            text=text,
            color=color,
            line_width=2,
            layer_name=item["layer"],
            measurement_value=Decimal(str(round(raw_value, 3))),
            measurement_unit=unit,
            created_by=owner,
            metadata_=ctx.meta(dwg_entity_id=f"e_{index}", dwg_entity_type=item["entity_type"]),
        )
        await session.flush()
        line = add_line(
            "dwg",
            description,
            bill_unit,
            quantity,
            "manual",
            metadata_=ctx.meta(
                dwg_drawing_id=str(drawing.id),
                dwg_annotation_id=str(annotation.id),
                linked_annotation_id=str(annotation.id),
                dwg_annotation_source=f"DWG: {text}",
                dwg_annotation_type=mtype,
                dwg_measurement_value=float(quantity),
                dwg_measurement_unit=unit,
                dwg_entity_id=f"e_{index}",
                dwg_entity_type=item["entity_type"],
                dwg_layer=item["layer"],
            ),
        )
        await session.flush()
        annotation.linked_boq_position_id = str(line.id)
    for markers, block_size, color, text, description in (
        (window_inserts, (1000.0, 300.0), "#ef4444", "Прозорец (блок ПРОЗОРЕЦ)",
         "Алуминиеви подпрозоречни поли — по брой прозорци"),
        (door_inserts, (1000.0, 1000.0), "#f97316", "Интериорна врата 80/205 (блок ВРАТА)",
         "Интериорни врати 80/205 — доставка и монтаж"),
    ):  # fmt: skip
        created = []
        for index, item in markers:
            created.append(
                ctx.add(
                    DwgAnnotation,
                    drawing_id=drawing.id,
                    drawing_version_id=version.id,
                    annotation_type="count",
                    geometry={"points": [_insert_centre(item, block_size)]},
                    text=text,
                    color=color,
                    line_width=2,
                    layer_name=item["layer"],
                    measurement_value=Decimal("1"),
                    measurement_unit="nr",
                    created_by=owner,
                    created_at=ctx.dt(-39, 10, len(created)),
                    metadata_=ctx.meta(dwg_entity_id=f"e_{index}", dwg_entity_type="INSERT"),
                )
            )
        await session.flush()
        line = add_line(
            "dwg",
            description,
            "бр.",
            Decimal(len(created)),
            "manual",
            metadata_=ctx.meta(
                dwg_drawing_id=str(drawing.id),
                dwg_annotation_id=str(created[0].id),
                linked_annotation_id=str(created[0].id),
                dwg_annotation_source=f"DWG: {text} × {len(created)}",
                dwg_annotation_type="count",
                dwg_measurement_value=float(len(created)),
                dwg_measurement_unit="nr",
                dwg_entity_type="INSERT",
                dwg_layer=markers[0][1]["layer"],
            ),
        )
        await session.flush()
        for annotation in created:
            annotation.linked_boq_position_id = str(line.id)

    # ── BIM model ────────────────────────────────────────────────────────
    backend = get_storage_backend()
    model_id = uuid.uuid4()
    await ledger.put(backend, bim_storage.geometry_key(project.id, model_id, ".dae"), dae_bytes)
    geometry_key = await ledger.put(backend, bim_storage.geometry_key(project.id, model_id, ".glb"), glb_bytes)
    await ledger.put(backend, bim_storage.original_cad_key(project.id, model_id, ".ifc"), ifc_bytes)
    model = ctx.add(
        BIMModel,
        id=model_id,
        name="Блок А — архитектура и конструкция",
        discipline="architecture",
        model_format="ifc",
        version="1",
        import_date=ctx.dt(-35).strftime("%Y-%m-%dT%H:%M:%SZ"),
        status="ready",
        element_count=len(elements),
        storey_count=len(storey_names()),
        bounding_box=model_bbox,
        canonical_file_path=geometry_key,
        created_at=ctx.dt(-35),
        metadata_=ctx.meta(
            source_file=IFC_NAME,
            # The mesh is written from the model's own geometry rather than
            # converted from the IFC by a CAD converter, which is what the
            # viewer's "generated geometry" caption says.
            geometry_type="procedural",
            geometry_quality="procedural",
        ),
    )
    await session.flush()
    rows = {}
    for element in elements:
        rows[element.guid] = ctx.add(BIMElement, model_id=model.id, **element_row_values(element))
    await session.flush()

    def pick(kind: str | tuple[str, ...]) -> list[ModelElement]:
        kinds = (kind,) if isinstance(kind, str) else kind
        return [e for e in elements if e.kind in kinds]

    def total(chosen: list[ModelElement], key: str) -> Decimal:
        return _q2(sum((Decimal(str(e.quantities[key])) for e in chosen), Decimal(0)))

    bim_specs = [
        ("Бетон C25/30 за плочи — 6 етажни плочи и покривна плоча", "м³", pick(("slab", "roof")), "Volume",
         "Плочи — бетон C25/30", "IfcSlab*, Slab*", None, "volume_m3"),
        ("Стоманобетонни стени на ядрото C25/30, 25 cm", "м³", pick("wall:core"), "Volume",
         "Стени на ядрото — бетон", "IfcWall*, Wall*", {"[pset_wallcommon] reference": "СБ-25"}, "volume_m3"),
        ("Зидария от керамични блокове 30 cm — външни стени (нето, без отвори)", "м²", pick("wall:external"), "Area",
         "Външни стени ВС-30 — зидария", "IfcWall*, Wall*", {"[pset_wallcommon] reference": "ВС-30"}, "area_m2"),
        ("Зидария от керамични блокове 20 cm — вътрешни стени", "м²", pick("wall:internal"), "Area",
         "Вътрешни стени ВТ-20 — зидария", "IfcWall*, Wall*", {"[pset_wallcommon] reference": "ВТ-20"}, "area_m2"),
        ("Преградни стени от керамични блокове 12 cm", "м²", pick("wall:partition"), "Area",
         "Преградни стени ПР-12", "IfcWall*, Wall*", {"[pset_wallcommon] reference": "ПР-12"}, "area_m2"),
        ("PVC прозорци с троен стъклопакет — всички етажи", "бр.", pick("window"), None,
         "PVC прозорци", "IfcWindow*, Window*", None, "count"),
        ("Входни врати за апартаменти 100/210", "бр.", pick("entrance_door"), None,
         "Входни врати В1", "IfcDoor*, Door*", {"[pset_doorcommon] reference": "В1"}, "count"),
        ("Врати към стълбището 120/210, EI 60", "бр.", pick("core_door"), None,
         "Врати към стълбището В2", "IfcDoor*, Door*", {"[pset_doorcommon] reference": "В2"}, "count"),
        ("Интериорни врати 80/205", "бр.", pick("interior_door"), None,
         "Интериорни врати В3", "IfcDoor*, Door*", {"[pset_doorcommon] reference": "В3"}, "count"),
    ]  # fmt: skip
    links = 0
    for description, unit, chosen, key, rule_name, type_filter, property_filter, source in bim_specs:
        quantity = total(chosen, key) if key else Decimal(len(chosen))
        ids = [str(rows[e.guid].id) for e in chosen]
        line = add_line(
            "bim",
            description,
            unit,
            quantity,
            "cad_import",
            cad_element_ids=ids,
            cad_model_id=model.id,
        )
        await session.flush()
        rule = ctx.add(
            BIMQuantityMap,
            name=rule_name,
            element_type_filter=type_filter,
            property_filter=property_filter,
            quantity_source=source,
            multiplier="1",
            unit=unit,
            waste_factor_pct="0",
            boq_target={"position_id": str(line.id)},
            is_active=True,
        )
        await session.flush()
        line.metadata_ = {**line.metadata_, "quantity_map_rule_id": str(rule.id), "bim_model_id": str(model.id)}
        for element in chosen:
            ctx.add(
                BOQElementLink,
                boq_position_id=line.id,
                bim_element_id=rows[element.guid].id,
                link_type="rule_based",
                confidence="high",
                rule_id=str(rule.id),
            )
            links += 1
    await session.flush()

    # ── The three files in the project's documents ───────────────────────
    upload_base = ctx.upload_base
    if upload_base is None:
        from app.modules.documents.service import UPLOAD_BASE

        upload_base = UPLOAD_BASE
    folder = Path(upload_base) / "bulgarian-demo" / str(project.id) / "drawings"
    for filename, content, mime_type, number, tags, description in (
        (PDF_NAME, pdf_bytes, "application/pdf", "А-101", ["ДЕМО", "Чертеж", "PDF"],
         "ДЕМО — архитектурен план на типов етаж, М 1:100. Отворете го в „Измерване от PDF“."),
        (DXF_NAME, dxf_bytes, "image/vnd.dxf", "А-101", ["ДЕМО", "Чертеж", "DXF"],
         "ДЕМО — същият план в DXF (mm, слоеве на български). Отворете го в „DWG/DXF измерване“."),
        (IFC_NAME, ifc_bytes, "application/x-step", "А-М01", ["ДЕМО", "BIM", "IFC"],
         "ДЕМО — IFC2X3 модел на блок А с количества и материали. Качен е и в BIM модулa."),
    ):  # fmt: skip
        path = ledger.write(folder / filename, content)
        ctx.add(
            Document,
            name=filename,
            description=description,
            category="drawing",
            file_size=len(content),
            mime_type=mime_type,
            file_path=str(path.resolve()),
            uploaded_by=owner,
            tags=tags,
            drawing_number=number,
            discipline="architecture",
            revision_code="P01",
        )
    await session.flush()
    return {
        "boq_id": str(survey.id),
        "takeoff_document_id": str(takeoff.id),
        "drawing_id": str(drawing.id),
        "bim_model_id": str(model.id),
        "measurements": len(measurements),
        "links": links,
    }


__all__ = [
    "DXF_NAME",
    "IFC_NAME",
    "OPENINGS",
    "PDF_NAME",
    "ROOMS",
    "WALLS",
    "ModelElement",
    "element_row_values",
    "install_drawings",
    "model_elements",
    "render_plan_pdf",
    "viewer_points",
    "write_block_ifc",
    "write_model_geometry",
    "write_plan_dxf",
]
