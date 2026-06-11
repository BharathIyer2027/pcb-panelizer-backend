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

LAST_CALCULATED_LAYOUT = {}

@app.get("/calculate")
def calculate_panel(
    pcb_w: float, pcb_h: float,
    margin: float = 8.0, spacing: float = 2.0,
    pcb2_w: float = 0.0, pcb2_h: float = 0.0, pcb2_count: int = 0
):
    global LAST_CALCULATED_LAYOUT

    if pcb_w <= 0 or pcb_h <= 0:
        return {"error": "PCB dimensions must be greater than 0."}

    # Industry Master Panel Definitive Database (converting inches to mm)
    standard_panels = [
        {"name": 'Standard 18"x24" Panel', "w": 457.0, "h": 610.0},
        {"name": 'Standard 21"x24" Panel', "w": 533.0, "h": 610.0}
    ]
    oversize_panels = [
        {"name": 'Oversize 27"x24" Panel', "w": 685.8, "h": 610.0},
        {"name": 'Supersize 28.2"x24.2" Panel', "w": 716.28, "h": 614.68}
    ]

    # Helper evaluation loop to run packing matrix tests on a given panel size
    def test_panel_capacity(p_w, p_h):
        u_w = p_w - (2 * margin)
        u_h = p_h - (2 * margin)
        if u_w <= 0 or u_h <= 0:
            return -1, 0, 0, 0, 0, "Standard"

        # Check Standard orientation
        cols_s = max(0, math.floor((u_w + spacing) / (pcb_w + spacing)))
        rows_s = max(0, math.floor((u_h + spacing) / (pcb_h + spacing)))
        total_s = cols_s * rows_s

        # Check Flipped orientation
        cols_r = max(0, math.floor((u_w + spacing) / (pcb_h + spacing)))
        rows_r = max(0, math.floor((u_h + spacing) / (pcb_w + spacing)))
        total_r = cols_r * rows_r

        if total_s >= total_r:
            return total_s, cols_s, rows_s, pcb_w, pcb_h, "Standard"
        else:
            return total_r, cols_r, rows_r, pcb_h, pcb_w, "Rotated 90 Deg"

    # Step 1: Filter check—Can the PCB physically fit inside at least one standard size?
    fits_standard = False
    for p in standard_panels:
        u_w = p["w"] - (2 * margin)
        u_h = p["h"] - (2 * margin)
        if (pcb_w <= u_w and pcb_h <= u_h) or (pcb_h <= u_w and pcb_w <= u_h):
            fits_standard = True
            break

    # Step 2: Choose pool based on fit check results
    target_pool = standard_panels if fits_standard else oversize_panels
    pool_type_note = "⭐ Optimized Standard Size" if fits_standard else "⚠️ Oversized Sheet Required"

    best_panel = None
    best_metrics = {}
    max_efficiency = -1

    # Step 3: Run optimization shootout across the chosen pool
    for p in target_pool:
        total_boards, cols, rows, pw, ph, orient = test_panel_capacity(p["w"], p["h"])
        
        if total_boards <= 0:
            continue

        # Generate structural coordinate items
        temp_boards = []
        for r in range(rows):
            for c in range(cols):
                temp_boards.append({
                    "id": f"P_{r}_{c}",
                    "x": margin + c * (pw + spacing),
                    "y": margin + r * (ph + spacing),
                    "w": pw, "h": ph, "type": "Primary"
                })

        # Process mixed-PCB gap nesting optimization routines
        placed_pcb2 = 0
        if pcb2_w > 0 and pcb2_h > 0 and pcb2_count > 0:
            main_consumed_w = cols * (pw + spacing) - spacing if cols > 0 else 0
            left_w = (p["w"] - (2 * margin)) - main_consumed_w - spacing
            if left_w >= pcb2_w:
                sec_cols = math.floor((left_w + spacing) / (pcb2_w + spacing))
                sec_rows = math.floor(( (p["h"] - (2 * margin)) + spacing) / (pcb2_h + spacing))
                for r in range(sec_rows):
                    for c in range(sec_cols):
                        if placed_pcb2 < pcb2_count:
                            temp_boards.append({
                                "id": f"S_{r}_{c}",
                                "x": margin + main_consumed_w + spacing + c * (pcb2_w + spacing),
                                "y": margin + r * (pcb2_h + spacing),
                                "w": pcb2_w, "h": pcb2_h, "type": "Secondary"
                            })
                            placed_pcb2 += 1

        # Calculate allocation efficiency numbers
        panel_area = p["w"] * p["h"]
        total_pcb_area = sum(b["w"] * b["h"] for b in temp_boards)
        efficiency = (total_pcb_area / panel_area) * 100

        if efficiency > max_efficiency:
            max_efficiency = efficiency
            best_panel = p
            best_metrics = {
                "total_boards": len(temp_boards),
                "orientation_chosen": orient + (f" (+{placed_pcb2} Secondary nested)" if placed_pcb2 > 0 else ""),
                "efficiency_percentage": round(efficiency, 2),
                "boards": temp_boards,
                "cols": cols, "rows": rows, "pw": pw, "ph": ph
            }

    # Handle layout exceptions if the board cannot fit on any sheet size
    if not best_panel:
        return {"error": "The individual board size is too massive to fit even on our Supersize (28.2x24.2) manufacturing lines."}

    # Generate industrial alignments based on winning sheet specs
    tooling_holes = [
        {"x": margin / 2, "y": margin / 2, "r": 1.5875},
        {"x": best_panel["w"] - margin / 2, "y": margin / 2, "r": 1.5875},
        {"x": margin / 2, "y": best_panel["h"] - margin / 2, "r": 1.5875},
        {"x": best_panel["w"] - margin / 2, "y": best_panel["h"] - margin / 2, "r": 1.5875}
    ]
    fiducials = [
        {"x": margin / 2 + 5, "y": margin / 2 + 5, "r": 0.5},
        {"x": best_panel["w"] - (margin / 2 + 5), "y": best_panel["h"] - (margin / 2 + 5), "r": 0.5}
    ]

    # Generate design optimizations suggestions
    suggestions = [f"🏭 Chosen Material: {best_panel['name']} ({pool_type_note})"]
    for tweak in [1.0, 2.0]:
        t_w, t_h = max(1.0, pcb_w - tweak), max(1.0, pcb_h - tweak)
        u_w_alt = best_panel["w"] - (2 * margin)
        u_h_alt = best_panel["h"] - (2 * margin)
        alt_c = math.floor((u_w_alt + spacing) / (t_w + spacing))
        alt_r = math.floor((u_h_alt + spacing) / (t_h + spacing))
        if (alt_c * alt_r) > (best_metrics["cols"] * best_metrics["rows"]):
            suggestions.append(f"💡 Layout Hack: Trimming primary PCB parameters by {tweak}mm fills another column/row array.")
            break

    LAST_CALCULATED_LAYOUT = {
        "panel_w": best_panel["w"], "panel_h": best_panel["h"], "boards": best_metrics["boards"],
        "tooling": tooling_holes, "fiducials": fiducials
    }

    return {
        "panel_width": best_panel["w"],
        "panel_height": best_panel["h"],
        "total_boards": best_metrics["total_boards"],
        "orientation_chosen": best_metrics["orientation_chosen"],
        "efficiency_percentage": best_metrics["efficiency_percentage"],
        "boards": best_metrics["boards"],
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
    
    msp.add_lwpolyline([(0,0), (pw,0), (pw,ph), (0,ph), (0,0)], close=True, dxfattribs={'layer': 'PANEL_BORDER', 'color': 3})
    
    for b in LAST_CALCULATED_LAYOUT["boards"]:
        x, y, w, h = b["x"], b["y"], b["w"], b["h"]
        layer_name = 'PCB_PRIMARY' if b["type"] == 'Primary' else 'PCB_SECONDARY'
        color = 1 if b["type"] == 'Primary' else 5
        msp.add_lwpolyline([(x,y), (x+w, y), (x+w, y+h), (x, y+h), (x,y)], close=True, dxfattribs={'layer': layer_name, 'color': color})
        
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