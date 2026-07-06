from dataclasses import dataclass
from typing import Literal, List

@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float

@dataclass
class Cut:
    cut_y: float
    cut_x: float
    corner: Literal['TL', 'TR', 'BL', 'BR'] = 'TL'
    units: int = 1

@dataclass
class PlacedCut:
    cut_id: str
    pos_x: float
    pos_y: float
    width: float
    height: float
    fits: bool
    corner: str

@dataclass
class PackingResult:
    placed: List[PlacedCut]
    free_rects: List[Rect]

def pack_roll_cuts(total_y: float, total_x: float, cuts: List[Cut]) -> PackingResult:
    placed: List[PlacedCut] = []
    free_rects: List[Rect] = [Rect(x=0.0, y=0.0, w=total_x, h=total_y)]
    EPS = 1e-5

    def intersect(r1: Rect, r2: Rect) -> bool:
        return not (
            r2.x >= r1.x + r1.w - EPS or
            r2.x + r2.w <= r1.x + EPS or
            r2.y >= r1.y + r1.h - EPS or
            r2.y + r2.h <= r1.y + EPS
        )

    for i, cut in enumerate(cuts):
        cw = cut.cut_x
        ch = cut.cut_y
        
        def get_score(r: Rect) -> float:
            cx, cy = r.x, r.y
            if cut.corner and 'R' in cut.corner:
                cx = r.x + r.w - cw
            if cut.corner and 'B' in cut.corner:
                cy = r.y + r.h - ch
            
            dev_x, dev_y = cx, cy
            if cut.corner == 'TR':
                dev_x = total_x - (cx + cw)
                dev_y = cy
            elif cut.corner == 'BL':
                dev_x = cx
                dev_y = total_y - (cy + ch)
            elif cut.corner == 'BR':
                dev_x = total_x - (cx + cw)
                dev_y = total_y - (cy + ch)
            
            return max(0, dev_x) * 1000000 + max(0, dev_y)

        free_rects.sort(key=get_score)

        best_match = None
        for r in free_rects:
            if r.w >= cw - EPS and r.h >= ch - EPS:
                best_match = r
                break

        cx, cy, fits = 0.0, 0.0, False
        if best_match:
            cx, cy = best_match.x, best_match.y
            if cut.corner and 'R' in cut.corner:
                cx = best_match.x + best_match.w - cw
            if cut.corner and 'B' in cut.corner:
                cy = best_match.y + best_match.h - ch
            fits = True

            cut_rect = Rect(x=cx, y=cy, w=cw, h=ch)
            new_free = []
            
            for r in free_rects:
                if intersect(r, cut_rect):
                    if r.y < cut_rect.y - EPS:
                        new_free.append(Rect(x=r.x, y=r.y, w=r.w, h=cut_rect.y - r.y))
                    if r.y + r.h > cut_rect.y + cut_rect.h + EPS:
                        new_free.append(Rect(x=r.x, y=cut_rect.y + cut_rect.h, w=r.w, h=(r.y + r.h) - (cut_rect.y + cut_rect.h)))
                    if r.x < cut_rect.x - EPS:
                        new_free.append(Rect(x=r.x, y=r.y, w=cut_rect.x - r.x, h=r.h))
                    if r.x + r.w > cut_rect.x + cut_rect.w + EPS:
                        new_free.append(Rect(x=cut_rect.x + cut_rect.w, y=r.y, w=(r.x + r.w) - (cut_rect.x + cut_rect.w), h=r.h))
                else:
                    new_free.append(r)
            
            filtered = []
            for i_idx, r_i in enumerate(new_free):
                is_sub = False
                for j_idx, r_j in enumerate(new_free):
                    if i_idx == j_idx:
                        continue
                    if (r_i.x >= r_j.x - EPS and r_i.y >= r_j.y - EPS and
                        r_i.x + r_i.w <= r_j.x + r_j.w + EPS and
                        r_i.y + r_i.h <= r_j.y + r_j.h + EPS):
                        is_sub = True
                        break
                if not is_sub:
                    filtered.append(r_i)
            
            free_rects = filtered
            
        placed.append(PlacedCut(
            cut_id=f"temp_{i}", 
            pos_x=cx, 
            pos_y=cy, 
            width=cw, 
            height=ch, 
            fits=fits, 
            corner=cut.corner
        ))

    return PackingResult(placed=placed, free_rects=free_rects)
