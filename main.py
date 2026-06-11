from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import math
import io
import ezdxf

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global memory to hold the last valid layout coordinates for DXF generation
LAST_CALCULATED_LAYOUT = {}

@app.get("/calculate")
def calculate_panel(
    panel_w: float, panel_h: float,
    pcb_w: float, pcb_h: float,
    margin: float = 5.0, spacing: float = 2.0,
    pcb2_w: float = 0.0, pcb2_h: float = 0.0, pcb2_count: int = 0
):
    global LAST_CALCULATED_LAYOUT

    if panel_w <= 0 or panel_h <= 0 or pcb_w <= 0 or pcb_h <= 0:
        return {"error": "Dimensions must be greater than 0."}
    
    usable_w = panel_w - (2 * margin)
    usable_h = panel_h - (2 * margin)
    
    if usable_w <= 0 or usable_h <= 0:
        return {"error": "Margins are too large for this panel size!"}

    # 1. Primary Grid Layout (Using standard or rotated optimization)
    cols_std = max(0, math.floor((usable_w + spacing) / (pcb_w + spacing)))
    rows_std = max(0, math.floor((usable_h + spacing) / (pcb_h + spacing)))
    
    cols_rot = max(0, math.floor((usable_w + spacing) / (pcb_h + spacing)))
    rows_rot = max(0, math.floor((usable_h + spacing) / (pcb_w + spacing)))
    
    if (cols_std * rows_std) >= (cols_rot * rows_rot):
        orient = "Standard"
        cols, rows = cols_std, rows_std
        pw, ph = pcb_w, pcb_h
    else:
        orient = "Rotated 90 Deg"
        cols, rows = cols_rot, rows_rot
        pw, ph = pcb_h, pcb_w

    boards = []
    # Generate coordinates for Primary Boards
    for r in range(rows):
        for c in range(cols):
            x = margin + c * (pw + spacing)
            y = margin + r * (ph + spacing)
            boards.append({"id": f"P_{r}_{c}", "x": x, "y": y, "w": pw, "h": ph, "type": "Primary"})

    # 2. Multi-PCB Secondary Nesting
    extra_note = ""
    if pcb2_w > 0 and pcb2_h > 0 and pcb2_count > 0:
        placed_pcb2 = 0
        # Check right leftover strip
        main_consumed_w = cols * (pw + spacing) - spacing if cols > 0 else 0
        left_w = usable_w - main_consumed_w - spacing
        if left_w >= pcb2_w:
            sec_cols = math.floor((left_w + spacing) / (pcb2_w + spacing))
            sec_rows = math.floor((usable_h + spacing) / (pcb2_h + spacing))
            for r in range(sec_rows):
                for c in range(sec_cols):
                    if placed_pcb2 < pcb2_count:
                        x = margin + main_consumed_w + spacing + c * (pcb2_w + spacing)
                        y = margin + r * (pcb2_h + spacing)
                        boards.append({"id": f"S_{r}_{c}", "x": x, "y": y, "w": pcb2_w, "h": pcb2_h, "type": "Secondary"})
                        placed_pcb2 += 1
        extra_note = f" (+{placed_pcb2} Secondary nested)"

    # 3. Tooling Holes & Fiducials Allocation (Industrial Specs)
    tooling_holes = [
        {"x": margin / 2, "y": margin / 2, "r": 1.5875},
        {"x": panel_w - margin / 2, "y": margin / 2, "r": 1.5875},
        {"x": margin / 2, "y": panel_h - margin / 2, "r": 1.5875},
        {"x": panel_w - margin / 2, "y": panel_h - margin / 2, "r": 1.5875}
    ]
    fiducials = [
        {"x": margin / 2 + 5, "y": margin / 2 + 5, "r": 0.5},
        {"x": panel_w - (margin / 2 + 5), "y": panel_h - (margin / 2 + 5), "r": 0.5}
    ]

    # Metrics
    total_pcb_area = sum(b["w"] * b["h"] for b in boards)
    efficiency = (total_pcb_area / (panel_w * panel_h)) * 100

    # 4. Smart Dynamic Advisor (No blanket gatekeeper)
    suggestions = []
    for tweak in [1.0, 2.0]:
        t_w, t_h = max(1.0, pcb_w - tweak), max(1.0, pcb_h - tweak)
        if math.floor((usable_w + spacing) / (t_w + spacing)) * math.floor((usable_h + spacing) / (t_h + spacing)) > (cols * rows):
            suggestions.append(f"💡 Design Tip: Trimming primary PCB by {tweak}mm yields an extra full block array!")
            break
    if efficiency < 70.0:
        suggestions.append("🏭 Pro Tip: Low sheet utilization detected. Try scaling panel to industry 457x610mm format.")

    # Cache calculations into memory for CAD generator endpoint
    LAST_CALCULATED_LAYOUT = {
        "panel_w": panel_w, "panel_h": panel_h, "boards": boards,
        "tooling": tooling_holes, "fiducials": fiducials
    }

    return {
        "total_boards": len(boards),
        "orientation_chosen": orient + extra_note,
        "efficiency_percentage": round(efficiency, 2),
        "boards": boards,
        "tooling": tooling_holes,
        "fiducials": fiducials,
        "suggestions": suggestions
    }

@app.get("/export-dxf")
def export_dxf():
    global LAST_CALCULATED_LAYOUT
    if not LAST_CALCULATED_LAYOUT:
        return {"error": "Run a calculation grid configuration first!"}
    
    doc = ezdxf.new('R2000')
    msp = doc.modelspace()
    
    pw = LAST_CALCULATED_LAYOUT["panel_w"]
    ph = LAST_CALCULATED_LAYOUT["panel_h"]
    
    # Draw Outer Panel Frame Layer
    msp.add_lwpolyline([(0,0), (pw,0), (pw,ph), (0,ph), (0,0)], close=True, dxfattribs={'layer': 'PANEL_BORDER', 'color': 3})
    
    # Draw child boards
    for b in LAST_CALCULATED_LAYOUT["boards"]:
        x, y, w, h = b["x"], b["y"], b["w"], b["h"]
        layer_name = 'PCB_PRIMARY' if b["type"] == 'Primary' else 'PCB_SECONDARY'
        color = 1 if b["type"] == 'Primary' else 5
        msp.add_lwpolyline([(x,y), (x+w, y), (x+w, y+h), (x, y+h), (x,y)], close=True, dxfattribs={'layer': layer_name, 'color': color})
        
    # Draw mechanical alignment constraints
    for t in LAST_CALCULATED_LAYOUT["tooling"]:
        msp.add_circle((t["x"], t["y"]), t["r"], dxfattribs={'layer': 'TOOLING_HOLES', 'color': 2})
    for f in LAST_CALCULATED_LAYOUT["fiducials"]:
        msp.add_circle((f["x"], f["y"]), f["r"], dxfattribs={'layer': 'FIDUCIALS', 'color': 4})
        
    out = io.StringIO()
    doc.write(out)
    return StreamingResponse(
        io.BytesIO(out.getvalue().encode('utf-8')),
        media_type="application/dxf",
        headers={"Content-Disposition": "attachment; filename=panel_layout_output.dxf"}
    )