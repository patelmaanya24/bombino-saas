import json
from algorithms.maxrects import pack_roll_cuts, Cut

# Example from the original spec logic
cuts = [
    Cut(cut_y=8.0, cut_x=1.5, corner="TL", units=1),
    Cut(cut_y=2.0, cut_x=2.0, corner="TR", units=1),
    Cut(cut_y=5.0, cut_x=1.0, corner="BL", units=1),
]

result = pack_roll_cuts(total_y=100.0, total_x=1.9, cuts=cuts)

print("--- CUTTING ENGINE PREVIEW ---")
print(f"Roll size: 100.0 x 1.9m")
for placed in result.placed:
    print(f"Cut {placed.width}x{placed.height}m placed at ({placed.pos_x}, {placed.pos_y}) [corner: {placed.corner}] Fits: {placed.fits}")
