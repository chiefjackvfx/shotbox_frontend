"""Depth Pro 2 Qt theme: palette, fonts and the Qt style sheet (design brief section 3)."""

from __future__ import annotations

from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPalette

# Palette (brief: dark graphite, one DP2 accent)
BG = "#111114"
PANEL = "#18181C"
RAISED = "#202026"
HOVER = "#26262E"
LINE = "#2A2A32"
LINE_STRONG = "#3A3A46"
TEXT = "#E9E9EF"
MUTED = "#8D8D9A"
FAINT = "#5C5C68"
DP_RED = "#FF2E55"
DP_MID = "#B0238F"
DP_PURPLE = "#7A22D6"
OK = "#3ECF8E"
WARN = "#F5A524"
ERR = "#FF7A45"

RADIUS = 8

# ---- theme tokens (Evangelion brief v3). apply_theme() rewrites these module globals; widgets
# read T.<NAME> at paint time, so a theme switch only needs a restyle + repaint.
STYLE = "graphite"        # graphite | eva | eoe
SCHEME = "shinji"         # eva colour scheme: nerv | shinji | asuka | rei
DETAILS = True            # subtle graphic details (hex grid, marks, scan lines, stars)
LABEL = MUTED             # caps section / panel labels
PRIMARY = DP_RED          # primary button fill (flat themes)
ACCENT_TEXT = "#FFFFFF"   # text on PRIMARY / accent fills
READY = DP_RED            # depth-ready marks
HEXC = "#123A1D"          # hex grid colour
RF = 6                    # field / pill radius
RM = 8                    # menu / panel radius

_GRAPHITE = {k: globals()[k] for k in (
    "BG", "PANEL", "RAISED", "HOVER", "LINE", "LINE_STRONG", "TEXT", "MUTED", "FAINT", "DP_RED",
    "DP_MID", "DP_PURPLE", "OK", "WARN", "ERR")}
_GRAPHITE.update(LABEL=MUTED, PRIMARY=DP_RED, ACCENT_TEXT="#FFFFFF", READY=DP_RED,
                 HEXC="#123A1D", RF=6, RM=8)

# EVA colour schemes: each pilot's EVA unit armour (brief section 3b); "nerv" = command orange
EVA_SCHEMES = {
    "nerv":   dict(name="Command orange", acc="#FF9830", line="#3A2A10", dim="#7D6A4C",
                   label="#B49A72", faint="#957F5B", data="#41D35A", alert="#FF2A1F", caution="#FFB000",
                   ready="#3FA9F5", steel="#C9C7BE", hexc="#123A1D"),
    "shinji": dict(name="Shinji \u00b7 Unit-01", acc="#A77BF0", line="#2E1D4A", dim="#7F6F9C",
                   label="#A99CC6", faint="#9A8BBA", data="#9BE34A", alert="#FF2A1F", caution="#FFB000",
                   ready="#5FD3F0", steel="#CFC8DE", hexc="#1F3D12"),
    "asuka":  dict(name="Asuka \u00b7 Unit-02", acc="#FF4B2B", line="#4A1A12", dim="#9C6A5C",
                   label="#C99A8C", faint="#B08272", data="#F2E9DA", alert="#F6E201", caution="#FFD27A",
                   ready="#5FD3F0", steel="#E9D6CC", hexc="#3A1610"),
    "rei":    dict(name="Rei \u00b7 Unit-00", acc="#5B9BFF", line="#16294A", dim="#62759A",
                   label="#9AAACB", faint="#7F91B8", data="#E8EEF5", alert="#FF2A1F", caution="#F6C700",
                   ready="#7FE0FF", steel="#C9D2DE", hexc="#14263F"),
}
SCHEME_ORDER = ["nerv", "shinji", "asuka", "rei"]

# End of Evangelion: night sky, red sea, pale sand, crosses of light (brief section 1b)
EOE = dict(BG="#0D0B26", PANEL="#120F30", RAISED="#1A1640", HOVER="#231E52", LINE="#2C2860",
           LINE_STRONG="#45407E", TEXT="#F3EAD3", MUTED="#A39DCC", FAINT="#8A85B8",
           DP_RED="#F27C6B", DP_MID="#F27C6B", DP_PURPLE="#F27C6B", OK="#7CF2A6",
           WARN="#F2C46D", ERR="#FF3D6E", LABEL="#B9A8F0", PRIMARY="#F3EAD3",
           ACCENT_TEXT="#0D0B26", READY="#7CF2A6", HEXC="#1A1747", RF=3, RM=4)
SAND, LAVENDER, CORAL, CROSS = "#F3EAD3", "#B9A8F0", "#F27C6B", "#7CF2A6"

THEMES = [("graphite", "Graphite"), ("eva", "Evangelion"), ("eoe", "End of Evangelion")]


def apply_theme(style="graphite", scheme="shinji", details=True):
    """Switch the module-level palette. Call stylesheet()/palette() again afterwards."""
    global STYLE, SCHEME, DETAILS
    g = globals()
    STYLE = style if style in dict(THEMES) else "graphite"
    SCHEME = scheme if scheme in EVA_SCHEMES else "shinji"
    DETAILS = bool(details)
    if STYLE == "graphite":
        g.update(_GRAPHITE)
    elif STYLE == "eoe":
        g.update(EOE)
    else:
        s = EVA_SCHEMES[SCHEME]
        g.update(BG="#000000", PANEL="#030303", RAISED="#0B0B0B", HOVER="#141414",
                 LINE=s["line"], LINE_STRONG=s["dim"], TEXT=s["steel"], MUTED=s["label"],
                 FAINT=s["faint"], DP_RED=s["acc"], DP_MID=s["acc"], DP_PURPLE=s["acc"],
                 OK=s["data"], WARN=s["caution"], ERR=s["alert"], LABEL=s["acc"],
                 PRIMARY=s["acc"], ACCENT_TEXT="#000000", READY=s["ready"], HEXC=s["hexc"],
                 RF=0, RM=0)


def flat() -> bool:
    return STYLE != "graphite"


def caps(text: str) -> str:
    """Eva themes set labels in capitals (show convention); graphite keeps the text."""
    return text.upper() if STYLE in ("eva", "eoe") else text


_SERIF = []


def serif_family():
    """Heavy Mincho for titles (Shippori Mincho B1 ExtraBold, OFL, bundled)."""
    if not _SERIF:
        from pathlib import Path
        f = Path(__file__).resolve().parent / "qt_assets" / "fonts" / "ShipporiMinchoB1-ExtraBold.ttf"
        fams = []
        if f.exists():
            i = QFontDatabase.addApplicationFont(str(f))
            fams = QFontDatabase.applicationFontFamilies(i) if i >= 0 else []
        _SERIF.append(next((x for x in fams if "ExtraBold" in x), fams[0] if fams else
                           pick_font(["Yu Mincho", "MS Mincho", "Times New Roman"], "Times New Roman")))
    return _SERIF[0]


def serif_font(px: float, stretch=72) -> QFont:
    """Mechanically compressed title type (the show squeezes Matisse EB horizontally)."""
    f = QFont(serif_family())
    f.setPixelSize(max(1, round(px)))
    f.setWeight(QFont.Weight.Black)
    f.setStretch(stretch)
    return f


def pick_font(candidates, fallback="Segoe UI"):
    fams = set(QFontDatabase.families())
    return next((f for f in candidates if f in fams), fallback)


def ui_family():
    if STYLE in ("eva", "eoe"):
        return pick_font(["Bahnschrift SemiCondensed", "Bahnschrift", "Arial Narrow", "Segoe UI"])
    return pick_font(["Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI"])


def mono_family():
    return pick_font(["Cascadia Mono", "Cascadia Code", "Consolas"], "Consolas")


def mono_font(pt=9.0, bold=False) -> QFont:
    f = QFont(mono_family())
    f.setPointSizeF(pt)
    f.setStyleHint(QFont.StyleHint.Monospace)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def ui_font(pt=9.0, weight=QFont.Weight.Normal) -> QFont:
    f = QFont(ui_family())
    f.setPointSizeF(pt)
    f.setWeight(weight if isinstance(weight, QFont.Weight) else QFont.Weight(int(weight)))
    return f


def palette() -> QPalette:
    p = QPalette()
    c = QColor
    p.setColor(QPalette.ColorRole.Window, c(BG))
    p.setColor(QPalette.ColorRole.WindowText, c(TEXT))
    p.setColor(QPalette.ColorRole.Base, c(BG))
    p.setColor(QPalette.ColorRole.AlternateBase, c(PANEL))
    p.setColor(QPalette.ColorRole.Text, c(TEXT))
    p.setColor(QPalette.ColorRole.PlaceholderText, c(FAINT))
    p.setColor(QPalette.ColorRole.Button, c(RAISED))
    p.setColor(QPalette.ColorRole.ButtonText, c(TEXT))
    p.setColor(QPalette.ColorRole.Highlight, c(DP_RED))
    p.setColor(QPalette.ColorRole.HighlightedText, c(ACCENT_TEXT))
    p.setColor(QPalette.ColorRole.ToolTipBase, c(RAISED))
    p.setColor(QPalette.ColorRole.ToolTipText, c(TEXT))
    p.setColor(QPalette.ColorRole.Link, c(DP_RED))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, c(FAINT))
    return p


def stylesheet() -> str:
    ui, mono = ui_family(), mono_family()
    from pathlib import Path
    CHEVRON = (Path(__file__).resolve().parent / "qt_assets" / "chevron_down.svg").as_posix()
    return f"""
* {{ font-family: "{ui}"; font-size: 9pt; color: {TEXT}; outline: 0; }}
QMainWindow, QWidget#Root {{ background: {BG}; }}
QWidget#Panel {{ background: {PANEL}; }}
QWidget#Header, QWidget#Footer {{ background: {PANEL}; }}
QFrame#HLine {{ background: {LINE}; max-height: 1px; min-height: 1px; border: 0; }}
QFrame#VLine {{ background: {LINE}; max-width: 1px; min-width: 1px; border: 0; }}
QLabel {{ background: transparent; }}
QLabel#Muted {{ color: {MUTED}; }}
QLabel#Faint {{ color: {FAINT}; }}
QLabel#Caps {{ color: {LABEL}; font-size: {8.5 if STYLE != 'graphite' else 8}pt; font-weight: {700 if STYLE != 'graphite' else 600}; letter-spacing: {1.4 if STYLE != 'graphite' else 0.6}px; }}
QLabel#Jp {{ color: {FAINT}; font-size: 7.5pt; }}
QLabel#Title {{ font-size: 11.5pt; font-weight: 600; }}
QLabel#Mono, QLabel#MonoMuted {{ font-family: "{mono}"; }}
QLabel#MonoMuted {{ color: {MUTED}; }}
QLabel#HintOk {{ color: {OK}; font-size: 8.5pt; }}
QLabel#HintWarn {{ color: {WARN}; font-size: 8.5pt; }}
QLabel#HintErr {{ color: {ERR}; font-size: 8.5pt; }}
QLabel#HintMuted {{ color: {MUTED}; font-size: 8.5pt; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {BG}; border: 1px solid {LINE}; border-radius: {RF}px;
    padding: 3px 7px; selection-background-color: {DP_RED}; min-height: 18px;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {LINE_STRONG}; }}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover {{ border-color: {LINE_STRONG}; }}
QLineEdit[mono="true"], QSpinBox[mono="true"] {{ font-family: "{mono}"; }}
QLineEdit[invalid="true"] {{ border-color: {ERR}; }}
QLineEdit, QSpinBox, QComboBox {{ color: {TEXT if STYLE == 'graphite' else (DP_RED if STYLE == 'eva' else SAND)}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {FAINT}; border-color: {PANEL}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: 0; }}
QComboBox::drop-down {{ border: 0; width: 20px; }}
QComboBox::down-arrow {{ image: url("{CHEVRON}"); width: 10px; height: 10px; margin-right: 6px; }}
QComboBox QAbstractItemView {{
    background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: {RF}px;
    selection-background-color: {HOVER}; padding: 4px; outline: 0;
}}
QPushButton#ColourspacePicker {{
    background: {BG}; border: 1px solid {LINE}; border-radius: {RF}px;
    color: {TEXT if STYLE == 'graphite' else (DP_RED if STYLE == 'eva' else SAND)};
    min-height: 18px; padding: 3px 22px 3px 7px; text-align: left;
}}
QPushButton#ColourspacePicker:hover, QPushButton#ColourspacePicker:focus {{ border-color: {LINE_STRONG}; }}
QPushButton#ColourspacePicker:disabled {{ color: {FAINT}; border-color: {PANEL}; }}
QPushButton#ColourspacePicker::menu-indicator {{
    image: url("{CHEVRON}"); subcontrol-position: right center; width: 10px; height: 10px; right: 6px;
}}
QMenu {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: {RM}px; padding: 5px; }}
QMenu::item {{ padding: 5px 22px 5px 12px; border-radius: {min(RF, 5)}px; }}
QMenu::item:selected {{ background: {HOVER}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 6px; }}
QMenu::indicator {{ width: 12px; height: 12px; margin-left: 4px; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE_STRONG}; border-radius: {RF}px; padding: 5px 8px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {LINE_STRONG}; border-radius: {min(RF, 3)}px; min-height: 30px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {FAINT}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {LINE_STRONG}; border-radius: {min(RF, 3)}px; min-width: 30px; margin: 2px 0; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: 0; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QListView#Queue {{ background: {PANEL if STYLE == "graphite" else "transparent"}; border: 0; padding: 2px 6px; }}
QPlainTextEdit#Log {{ background: {BG}; border: 1px solid {LINE}; border-radius: {RF}px;
    font-family: "{mono}"; font-size: 8.5pt; color: {MUTED}; padding: 4px; }}

QTableWidget#Guide {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: {RM}px;
    gridline-color: {LINE}; }}
QHeaderView::section {{ background: {PANEL}; color: {MUTED}; border: 0; border-bottom: 1px solid {LINE};
    padding: 7px 8px; font-size: 8pt; font-weight: 600; }}
QTableCornerButton::section {{ background: {PANEL}; border: 0; }}
QSplitter::handle {{ background: {LINE}; }}
QSplitter::handle:hover {{ background: {LINE_STRONG}; }}
"""
