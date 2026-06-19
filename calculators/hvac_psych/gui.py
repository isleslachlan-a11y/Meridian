"""
gui.py
======
Tkinter graphical user interface for the HVAC Psychrometric Chart
application.
 
Layout
------
  Left panel  : Input widgets (outdoor / indoor / loads / ventilation / supply)
  Right panel : Output results + embedded matplotlib psychrometric chart
  Bottom bar  : Calculate / Clear / Export buttons + status label
 
All calculation logic is delegated to hvac_calcs.py and solver.py.
"""
 
from __future__ import annotations
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from typing import Optional
import sys
import os
 
import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
 
# Add parent directory to path so modules resolve correctly
sys.path.insert(0, os.path.dirname(__file__))
 
from constants import PATM_KPA
from psychrometrics import PsychrometricState
from hvac_calcs import HVACResults, run_hvac_calculations
from solver import solve_adp
from chart import build_psychrometric_chart
from utils import (
    fmt_temp, fmt_rh, fmt_w, fmt_h, fmt_kw, fmt_flow, fmt_factor,
    validate_inputs,
)
 
 
# ===========================================================================
# Colour scheme / fonts
# ===========================================================================
BG_DARK   = "#1e2130"
BG_PANEL  = "#252a3d"
BG_INPUT  = "#2f3550"
BG_OUTPUT = "#1a2035"
FG_WHITE  = "#e8eaf6"
FG_MUTED  = "#90a4ae"
ACCENT    = "#4fc3f7"
SUCCESS   = "#80cbc4"
WARNING   = "#ffcc80"
ERROR_COL = "#ef9a9a"
 
FONT_TITLE  = ("Segoe UI", 12, "bold")
FONT_LABEL  = ("Segoe UI", 9)
FONT_BOLD   = ("Segoe UI", 9, "bold")
FONT_MONO   = ("Consolas", 9)
FONT_BIG    = ("Segoe UI", 11, "bold")
 
 
# ===========================================================================
# Main application window
# ===========================================================================
 
class HVACApp(tk.Tk):
    """Root application window."""
 
    def __init__(self) -> None:
        super().__init__()
        self.title("HVAC Psychrometric Chart  —  Summer Cooling / Dehumidification")
        self.geometry("1440x860")
        self.minsize(1100, 680)
        self.configure(bg=BG_DARK)
 
        # Current chart figure reference
        self._fig:    Optional[Figure]              = None
        self._canvas: Optional[FigureCanvasTkAgg]  = None
        self._results: Optional[HVACResults]        = None
 
        self._build_ui()
        self._set_defaults()
 
    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
 
    def _build_ui(self) -> None:
        """Construct all widgets."""
        # Top-level paned window (left=inputs, right=chart+outputs)
        paned = tk.PanedWindow(self, orient=tk.HORIZONTAL, bg=BG_DARK,
                               sashwidth=6, sashrelief=tk.RAISED)
        paned.pack(fill=tk.BOTH, expand=True, padx=6, pady=(6, 0))
 
        # ── Left panel ─────────────────────────────────────────────────
        left_frame = tk.Frame(paned, bg=BG_PANEL, width=310)
        left_frame.pack_propagate(False)
        paned.add(left_frame, minsize=280)
 
        self._build_input_panel(left_frame)
 
        # ── Right panel (scrollable) ───────────────────────────────────
        right_container = tk.Frame(paned, bg=BG_DARK)
        paned.add(right_container, minsize=700)

        # Canvas + scrollbar ONLY for right side
        self._right_canvas = tk.Canvas(right_container, bg=BG_DARK, highlightthickness=0)
        self._right_scrollbar = ttk.Scrollbar(
            right_container, orient="vertical", command=self._right_canvas.yview
        )   

        self._right_canvas.configure(yscrollcommand=self._right_scrollbar.set)

        self._right_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self._right_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # This is the actual scrollable frame (everything goes inside here)
        self._right_frame = tk.Frame(self._right_canvas, bg=BG_DARK)
        self._right_canvas_window = self._right_canvas.create_window(
            (0, 0), window=self._right_frame, anchor="nw"
        )

        # Update scroll region dynamically
        def _on_configure(event):
            self._right_canvas.configure(scrollregion=self._right_canvas.bbox("all"))

        self._right_frame.bind("<Configure>", _on_configure)

        # Mouse wheel scrolling (Windows/Linux)
        def _on_mousewheel(event):
            self._right_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self._right_canvas.bind_all("<MouseWheel>", _on_mousewheel)

        # Build UI INSIDE scrollable right frame
        self._build_chart_area(self._right_frame)
        self._build_output_panel(self._right_frame)
 
        # ── Bottom button bar ──────────────────────────────────────────
        self._build_button_bar()
 
    # ---- Input panel -------------------------------------------------
 
    def _build_input_panel(self, parent: tk.Frame) -> None:
        """Build the left-side input panel with labelled entry widgets."""
        header = tk.Label(parent, text="⚙  Design Inputs",
                          bg=BG_PANEL, fg=ACCENT, font=FONT_TITLE)
        header.pack(fill=tk.X, padx=10, pady=(10, 4))
        ttk.Separator(parent, orient="horizontal").pack(fill=tk.X, padx=8, pady=2)
 
        canvas = tk.Canvas(parent, bg=BG_PANEL, highlightthickness=0)
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        self._input_frame = tk.Frame(canvas, bg=BG_PANEL)
 
        self._input_frame.bind("<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self._input_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
 
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
 
        self._entries: dict[str, tk.StringVar] = {}
 
        sections = [
            ("🌤  Outdoor Design", [
                ("outdoor_tdb", "Dry-Bulb Temperature (°C)", "35.0"),
                ("outdoor_twb", "Wet-Bulb Temperature (°C)", "24.0"),
            ]),
            ("🏠  Indoor Design", [
                ("indoor_tdb", "Dry-Bulb Temperature (°C)", "24.0"),
                ("indoor_rh",  "Relative Humidity (%)",     "50.0"),
            ]),
            ("🔥  Room Loads", [
                ("rsh", "Sensible Heat (W)", "10000"),
                ("rlh", "Latent Heat (W)",   "3000"),
            ]),
            ("💨  Ventilation", [
                ("v_outdoor", "Outdoor Airflow (L/s)", "50"),
            ]),
            ("❄  Cooling Coil", [
                ("bf", "Bypass Factor", "0.10"),
            ]),
        ]
 
        for section_title, fields in sections:
            self._add_section(self._input_frame, section_title, fields)
 
    def _add_section(self, parent: tk.Frame, title: str,
                     fields: list[tuple[str, str, str]]) -> None:
        """Add a labelled section of input fields to the input panel."""
        section = tk.Frame(parent, bg=BG_PANEL)
        section.pack(fill=tk.X, padx=8, pady=(10, 2))
 
        tk.Label(section, text=title, bg=BG_PANEL, fg=WARNING,
                 font=FONT_BOLD).pack(anchor=tk.W, pady=(0, 4))
 
        for key, label_text, default in fields:
            row = tk.Frame(section, bg=BG_INPUT, bd=0)
            row.pack(fill=tk.X, pady=2, padx=2)
            row.columnconfigure(1, weight=1)
 
            tk.Label(row, text=label_text, bg=BG_INPUT, fg=FG_MUTED,
                     font=FONT_LABEL, wraplength=170, justify=tk.LEFT,
                     anchor=tk.W).grid(row=0, column=0, padx=(8, 4),
                                       pady=6, sticky="w")
 
            var = tk.StringVar(value=default)
            self._entries[key] = var
            entry = tk.Entry(row, textvariable=var, bg="#3d4466",
                             fg=FG_WHITE, font=FONT_MONO, bd=0,
                             insertbackground=ACCENT, width=10,
                             justify=tk.RIGHT)
            entry.grid(row=0, column=1, padx=(4, 8), pady=6, sticky="e")
 
    # ---- Chart area --------------------------------------------------
 
    def _build_chart_area(self, parent: tk.Frame) -> None:
        """Reserve space for the embedded matplotlib canvas."""
        self._chart_frame = tk.Frame(parent, bg=BG_DARK)
        self._chart_frame.pack(fill=tk.BOTH, expand=True)
 
        # Placeholder label before first calculation
        self._placeholder = tk.Label(
            self._chart_frame,
            text="Psychrometric chart will appear here after calculation.",
            bg=BG_DARK, fg=FG_MUTED, font=("Segoe UI", 11),
        )
        self._placeholder.pack(expand=True)
 
    # ---- Output panel ------------------------------------------------
 
    def _build_output_panel(self, parent: tk.Frame) -> None:
        """Build the results summary strip below the chart."""
        out_frame = tk.Frame(parent, bg=BG_OUTPUT, height=180)
        out_frame.pack(fill=tk.X, padx=0, pady=0)
        out_frame.pack_propagate(False)
 
        tk.Label(out_frame, text="📊  Calculation Results",
                 bg=BG_OUTPUT, fg=ACCENT, font=FONT_BOLD).pack(
                     anchor=tk.W, padx=12, pady=(6, 2))
 
        # Grid of result labels (two rows × multiple columns)
        grid = tk.Frame(out_frame, bg=BG_OUTPUT)
        grid.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)
 
        self._result_vars: dict[str, tk.StringVar] = {}
 
        result_fields = [
            # (key, display_label) – arranged left→right, top→bottom
            ("rshf",       "RSHF"),
            ("eshf",       "ESHF"),
            ("bf",         "Bypass Factor"),
            ("oath",       "OA Total Heat"),
            ("gth",        "Grand Total Heat"),
            ("vs",         "Supply Airflow"),
            ("v_return",   "Return Airflow"),
            ("adp_tdb",    "ADP Temp"),
            ("mixed_tdb",  "Mixed Air DB"),
            ("mixed_w",    "Mixed Air W"),
            ("lc_tdb",     "Leaving Coil DB"),
            ("lc_rh",      "Leaving Coil RH"),
        ]
 
        cols = 6
        for idx, (key, label) in enumerate(result_fields):
            col = idx % cols
            row = idx // cols
 
            cell = tk.Frame(grid, bg=BG_INPUT, padx=6, pady=4)
            cell.grid(row=row, column=col, padx=4, pady=3, sticky="nsew")
            grid.columnconfigure(col, weight=1)
 
            tk.Label(cell, text=label, bg=BG_INPUT, fg=FG_MUTED,
                     font=("Segoe UI", 7, "bold")).pack(anchor=tk.W)
 
            var = tk.StringVar(value="—")
            self._result_vars[key] = var
            tk.Label(cell, textvariable=var, bg=BG_INPUT, fg=SUCCESS,
                     font=("Consolas", 10, "bold")).pack(anchor=tk.W)
 
    # ---- Button bar --------------------------------------------------
 
    def _build_button_bar(self) -> None:
        """Build the bottom action bar."""
        bar = tk.Frame(self, bg=BG_DARK, height=46)
        bar.pack(fill=tk.X, side=tk.BOTTOM, padx=6, pady=4)
 
        btn_style = dict(
            bg="#37474f", fg=FG_WHITE, font=FONT_BOLD,
            bd=0, padx=18, pady=8, cursor="hand2",
            activebackground="#546e7a", activeforeground="white",
            relief=tk.FLAT,
        )
 
        tk.Button(bar, text="  ▶  Calculate",
                  command=self._on_calculate,
                  bg="#1565c0", **{k: v for k, v in btn_style.items()
                                   if k not in ("bg",)}).pack(
                      side=tk.LEFT, padx=(0, 6))
 
        tk.Button(bar, text="  ✕  Clear",
                  command=self._on_clear, **btn_style).pack(side=tk.LEFT, padx=6)
 
        tk.Button(bar, text="  💾  Export Plot",
                  command=self._on_export, **btn_style).pack(side=tk.LEFT, padx=6)
 
        self._status_var = tk.StringVar(value="Ready  —  enter design conditions and click Calculate.")
        tk.Label(bar, textvariable=self._status_var,
                 bg=BG_DARK, fg=FG_MUTED, font=FONT_LABEL).pack(
                     side=tk.LEFT, padx=16)
 
    # ------------------------------------------------------------------
    # Default values
    # ------------------------------------------------------------------
 
    def _set_defaults(self) -> None:
        """Pre-populate input fields with a representative summer design."""
        defaults = {
            "outdoor_tdb": "35.0",
            "outdoor_twb": "24.0",
            "indoor_tdb":  "24.0",
            "indoor_rh":   "50.0",
            "rsh":         "12000",
            "rlh":         "4000",
            "v_outdoor":   "80",
            "bf": "0.10",
        }
        for key, val in defaults.items():
            if key in self._entries:
                self._entries[key].set(val)
 
    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------
 
    def _on_calculate(self) -> None:
        """Read inputs, validate, run calculations, update chart + outputs."""
        try:
            outdoor_tdb  = float(self._entries["outdoor_tdb"].get())
            outdoor_twb  = float(self._entries["outdoor_twb"].get())
            indoor_tdb   = float(self._entries["indoor_tdb"].get())
            indoor_rh    = float(self._entries["indoor_rh"].get())
            rsh          = float(self._entries["rsh"].get())
            rlh          = float(self._entries["rlh"].get())
            v_outdoor_ls = float(self._entries["v_outdoor"].get())
            bf = float(self._entries["bf"].get())
        except ValueError:
            messagebox.showerror("Input Error",
                                 "All fields must contain valid numbers.")
            return
 
        # Validate
        errors = validate_inputs(
            outdoor_tdb, outdoor_twb, indoor_tdb, indoor_rh, rsh, rlh, v_outdoor_ls,
            )
        if errors:
            messagebox.showerror("Design Input Errors",
                                 "\n".join(f"• {e}" for e in errors))
            return
 
        self._status_var.set("Calculating…")
        self.update_idletasks()
 
        try:
            # --- Step 1: partial run to get ESHF and converged mixed-air ---
            partial = run_hvac_calculations(
                outdoor_tdb, outdoor_twb, indoor_tdb, indoor_rh,
                rsh, rlh, v_outdoor_ls, bf,
                adp_state=None,
                patm_kpa=PATM_KPA,
            )
 
            # Warn the user if ESHF was out of range and had to be clamped
            if partial.eshf_clamped:
                messagebox.showwarning(
                    "ESHF Warning",
                    f"Effective Sensible Heat Factor ({partial.eshf:.3f} after clamping) "
                    "is outside the normal range [0.50 \u2013 0.99].\n\n"
                    "This usually means outdoor air is much cooler/drier than the room "
                    "or the latent load is near zero.  Results may be approximate.",
                )
 
            # --- Step 2: solve ADP anchored at converged mixed-air state ---
            # Using mixed air (not room air) as the ESHF-line anchor is more
            # accurate when the outdoor air fraction is significant.
            adp = solve_adp(
                room=partial.mixed,
                eshf=partial.eshf,
                patm_kpa=PATM_KPA,
            )
 
            # --- Step 3: full run with the corrected ADP -------------------
            results = run_hvac_calculations(
                outdoor_tdb, outdoor_twb, indoor_tdb, indoor_rh, rsh, rlh, v_outdoor_ls, bf,
                adp_state=adp,
                patm_kpa=PATM_KPA,
            )
            self._results = results
 
        except Exception as exc:
            messagebox.showerror("Calculation Error", str(exc))
            self._status_var.set(f"Error: {exc}")
            return
 
        self._update_outputs(results)
        self._draw_chart(results)
        self._status_var.set(
            f"Done  —  ESHF = {results.eshf:.3f}   BF = {results.bf:.3f}   "
            f"Vs = {results.vs*1000:.1f} L/s"
        )
 
    def _on_clear(self) -> None:
        """Reset inputs to defaults and clear outputs."""
        self._set_defaults()
        for var in self._result_vars.values():
            var.set("—")
        # Clear chart
        if self._canvas:
            self._canvas.get_tk_widget().destroy()
            self._canvas = None
        if self._fig:
            import matplotlib.pyplot as plt
            plt.close(self._fig)
            self._fig = None
        self._placeholder.pack(expand=True)
        self._status_var.set("Cleared  —  enter design conditions and click Calculate.")
 
    def _on_export(self) -> None:
        """Save the current chart as a PNG / PDF file."""
        if self._fig is None:
            messagebox.showinfo("Export", "No chart to export yet. Run a calculation first.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".png",
            filetypes=[("PNG image", "*.png"), ("PDF document", "*.pdf"),
                       ("SVG vector", "*.svg")],
            title="Export Psychrometric Chart",
        )
        if path:
            self._fig.savefig(path, dpi=150, bbox_inches="tight")
            messagebox.showinfo("Export", f"Chart saved to:\n{path}")
 
    # ------------------------------------------------------------------
    # Output update helpers
    # ------------------------------------------------------------------
 
    def _update_outputs(self, r: HVACResults) -> None:
        """Populate the results panel from an HVACResults object."""
        self._result_vars["rshf"].set(fmt_factor(r.rshf))
        self._result_vars["eshf"].set(fmt_factor(r.eshf))
        self._result_vars["bf"].set(fmt_factor(r.bf))
        self._result_vars["oath"].set(fmt_kw(r.oath))
        self._result_vars["gth"].set(fmt_kw(r.gth))
        self._result_vars["vs"].set(fmt_flow(r.vs))
        self._result_vars["v_return"].set(fmt_flow(r.v_return))
        self._result_vars["adp_tdb"].set(fmt_temp(r.adp.tdb) if r.adp else "—")
        self._result_vars["mixed_tdb"].set(fmt_temp(r.mixed.tdb) if r.mixed else "—")
        self._result_vars["mixed_w"].set(fmt_w(r.mixed.w) if r.mixed else "—")
        self._result_vars["lc_tdb"].set(fmt_temp(r.leaving_coil.tdb) if r.leaving_coil else "—")
        self._result_vars["lc_rh"].set(fmt_rh(r.leaving_coil.rh) if r.leaving_coil else "—")
 
    def _draw_chart(self, results: HVACResults) -> None:
        """Render the psychrometric chart in the chart area."""
        # Destroy previous canvas
        if self._canvas:
            self._canvas.get_tk_widget().destroy()
        if self._fig:
            import matplotlib.pyplot as plt
            plt.close(self._fig)
 
        # Hide placeholder
        self._placeholder.pack_forget()
 
        # Build figure
        self._fig = build_psychrometric_chart(results, patm_kpa=PATM_KPA,
                                               figsize=(12, 6))
 
        # Embed in tkinter
        self._canvas = FigureCanvasTkAgg(self._fig, master=self._chart_frame)
        self._canvas.draw()
        widget = self._canvas.get_tk_widget()
        widget.pack(fill=tk.BOTH, expand=True)
 
        # Optional matplotlib navigation toolbar
        toolbar_frame = tk.Frame(self._chart_frame, bg=BG_DARK)
        toolbar_frame.pack(fill=tk.X)
        toolbar = NavigationToolbar2Tk(self._canvas, toolbar_frame)
        toolbar.config(bg=BG_DARK)
        toolbar.update()