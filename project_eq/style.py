from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


def apply_style(window, dark, glass):
    bg, card, text, dim, edge, hover = (
        ("#151a23", "#1c2431", "#edf1f7", "#adbbce", "#323f51", "#29364b") if dark
        else ("#f1f4f9", "#ffffff", "#202b3e", "#50637c", "#dce3ed", "#e8effa")
    )
    panel = ("rgba(21, 26, 35, 208)" if dark else "rgba(241, 244, 249, 208)") if glass else bg
    palette = QPalette()
    for role, color in {
        QPalette.ColorRole.Window: bg, QPalette.ColorRole.WindowText: text,
        QPalette.ColorRole.Base: card, QPalette.ColorRole.Text: text,
        QPalette.ColorRole.Button: card, QPalette.ColorRole.ButtonText: text,
        QPalette.ColorRole.Highlight: "#2859cb", QPalette.ColorRole.HighlightedText: "#ffffff",
    }.items():
        palette.setColor(role, QColor(color))
    QApplication.instance().setPalette(palette)
    window.setStyleSheet(f"""
        QWidget {{ color: {text}; }}
        QWidget#surface {{ background: {panel}; border: 1px solid {edge}; border-radius: 18px; }}
        QFrame#card {{ background: {card}; border: 1px solid {edge}; border-radius: 13px; }}
        QLabel#title {{ font-size: 23px; font-weight: 700; }}
        QLabel#section {{ font-size: 16px; font-weight: 700; }}
        QLabel#note {{ color: {dim}; }}
        QPushButton {{ background: {card}; border: 1px solid {edge}; border-radius: 8px; padding: 7px 12px; }}
        QPushButton:hover, QPushButton:checked {{ background: {hover}; }}
        QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border: 1px solid #4774e1; }}
        QPushButton:disabled {{ color: {dim}; background: {bg}; }}
        QPushButton#primary {{ background: #2556c9; color: white; border-color: #2556c9; font-weight: 600; }}
        QPushButton#primary:hover {{ background: #1945aa; }}
        QPushButton#primary:disabled {{ background: {hover}; color: {dim}; border-color: {edge}; }}
        QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QListWidget {{
            background: {card}; border: 1px solid {edge}; border-radius: 8px; padding: 6px;
            selection-background-color: #2859cb; selection-color: white;
        }}
        QComboBox {{ padding-left: 9px; padding-right: 26px; }}
        QComboBox::drop-down {{
            subcontrol-origin: padding; subcontrol-position: top right;
            width: 25px; border: none; background: transparent;
        }}
        QComboBox::down-arrow {{ width: 0; height: 0; }}
        QComboBox QAbstractItemView {{ background: {card}; }}
        QScrollArea, QWidget#page {{ background: transparent; border: 0; }}
        QScrollBar:vertical {{ width: 9px; background: transparent; }}
        QScrollBar::handle:vertical {{ background: {edge}; border-radius: 4px; min-height: 28px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    """)


def setup_font(app):
    font = QFont("Segoe UI", 10)
    font.setFamilies(["Segoe UI", "Microsoft YaHei UI", "Noto Sans CJK SC", "sans-serif"])
    app.setFont(font)
