from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


def apply_style(window, dark, glass):
    bg, card, text, dim, edge, hover, soft, nav, input_bg = (
        (
            "#12151b", "#1b2028", "#edf1f6", "#929cab", "#2c333e",
            "#29313d", "#222933", "#171b22", "#161a21",
        ) if dark else (
            "#f4f6f8", "#ffffff", "#202633", "#7a8494", "#e5e9ef",
            "#eef2f7", "#f5f7fa", "#edf0f4", "#fafbfc",
        )
    )
    accent = "#6f8fff" if dark else "#315fd5"
    accent_hover = "#86a2ff" if dark else "#284fb9"
    danger = "#ff8d98" if dark else "#c44b56"
    panel = ("rgba(18, 21, 27, 232)" if dark else "rgba(244, 246, 248, 232)") if glass else bg

    palette = QPalette()
    for role, color in {
        QPalette.ColorRole.Window: bg,
        QPalette.ColorRole.WindowText: text,
        QPalette.ColorRole.Base: input_bg,
        QPalette.ColorRole.Text: text,
        QPalette.ColorRole.Button: card,
        QPalette.ColorRole.ButtonText: text,
        QPalette.ColorRole.Highlight: accent,
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.PlaceholderText: dim,
    }.items():
        palette.setColor(role, QColor(color))
    QApplication.instance().setPalette(palette)

    window.setStyleSheet(f"""
        QWidget {{ color: {text}; font-size: 13px; }}
        QWidget#surface {{
            background: {panel}; border: 1px solid {edge}; border-radius: 16px;
        }}
        QFrame#card, QFrame#chatCard {{
            background: {card}; border: 1px solid {edge}; border-radius: 13px;
        }}
        QFrame#divider {{ background: {edge}; border: none; }}
        QWidget#navBar {{ background: {nav}; border-radius: 10px; }}

        QLabel#title {{ font-size: 21px; font-weight: 600; }}
        QLabel#section {{ font-size: 15px; font-weight: 600; }}
        QLabel#note {{ color: {dim}; font-size: 12px; }}
        QLabel#fieldLabel {{ color: {dim}; font-size: 12px; font-weight: 500; }}
        QLabel#metric {{ font-size: 20px; font-weight: 600; }}
        QLabel#badge {{
            color: {dim}; background: {soft}; border-radius: 5px;
            padding: 3px 7px; font-size: 11px; font-weight: 500;
        }}

        QPushButton {{
            background: {card}; border: 1px solid {edge}; border-radius: 7px;
            padding: 7px 12px; min-height: 18px;
        }}
        QPushButton:hover {{ background: {hover}; }}
        QPushButton:pressed {{ background: {soft}; }}
        QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus,
        QComboBox:focus, QSpinBox:focus {{ border: 1px solid {accent}; }}
        QPushButton:disabled {{ color: {dim}; background: {bg}; }}
        QPushButton#primary {{
            background: {accent}; color: white; border: 1px solid {accent};
            border-radius: 8px; padding: 9px 18px; font-weight: 600;
        }}
        QPushButton#primary:hover {{ background: {accent_hover}; border-color: {accent_hover}; }}
        QPushButton#primary:pressed {{ background: {accent_hover}; }}
        QPushButton#primary:disabled {{ background: {hover}; color: {dim}; border-color: {edge}; }}
        QPushButton#secondary {{
            background: {soft}; border: 1px solid transparent; padding: 7px 12px;
        }}
        QPushButton#secondary:hover {{ background: {hover}; }}
        QPushButton#ghost {{
            background: transparent; color: {dim}; border: none; padding: 5px 4px;
        }}
        QPushButton#ghost:hover {{ background: transparent; color: {text}; }}
        QPushButton#ghost:focus {{ border: none; color: {accent}; }}
        QPushButton#danger {{
            background: transparent; color: {danger}; border: none; padding: 5px 4px;
        }}
        QPushButton#danger:hover {{ background: transparent; text-decoration: underline; }}
        QPushButton#windowButton, QPushButton#closeButton {{
            background: transparent; border: none; color: {dim};
            padding: 5px 8px; min-width: 20px; font-size: 12px;
        }}
        QPushButton#closeButton {{ font-size: 19px; font-weight: 400; padding: 2px 8px 5px; }}
        QPushButton#windowButton:hover {{ background: {hover}; color: {text}; }}
        QPushButton#windowButton:checked {{ background: {soft}; color: {accent}; }}
        QPushButton#closeButton:hover {{ background: #e65454; color: white; }}
        QPushButton#navButton {{
            background: transparent; border: none; border-radius: 7px;
            color: {dim}; padding: 7px 10px; font-weight: 500;
        }}
        QPushButton#navButton:hover {{ color: {text}; background: {hover}; }}
        QPushButton#navButton:checked {{
            background: {card}; color: {text}; border: none; font-weight: 600;
        }}

        QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QListWidget {{
            background: {input_bg}; border: 1px solid {edge}; border-radius: 8px;
            padding: 7px 9px; min-height: 20px;
            selection-background-color: {accent}; selection-color: white;
        }}
        QPlainTextEdit {{ padding: 10px; }}
        QPlainTextEdit#transcript {{ padding: 12px; }}
        QComboBox {{ padding-left: 10px; padding-right: 28px; }}
        QComboBox#modelPicker {{ font-size: 12px; padding-top: 6px; padding-bottom: 6px; }}
        QComboBox::drop-down {{
            subcontrol-origin: padding; subcontrol-position: top right;
            width: 27px; border: none; background: transparent;
        }}
        QComboBox::down-arrow {{ width: 0; height: 0; }}
        QComboBox QAbstractItemView {{
            background: {card}; border: 1px solid {edge}; border-radius: 7px;
            padding: 4px; outline: none;
        }}
        QComboBox QAbstractItemView::item {{ min-height: 28px; padding: 3px 7px; }}
        QSpinBox::up-button, QSpinBox::down-button {{ border: none; background: transparent; width: 18px; }}
        QCheckBox {{ spacing: 7px; }}
        QCheckBox::indicator {{ width: 15px; height: 15px; }}
        QListWidget {{ padding: 6px; }}
        QListWidget::item {{ padding: 7px; border-radius: 5px; }}
        QListWidget::item:selected {{ background: {hover}; color: {text}; }}

        QProgressBar {{
            background: {soft}; border: none; border-radius: 4px; min-height: 8px; max-height: 8px;
        }}
        QProgressBar::chunk {{ background: {accent}; border-radius: 4px; }}
        QMenu {{
            background: {card}; border: 1px solid {edge}; border-radius: 8px; padding: 5px;
        }}
        QMenu::item {{ padding: 7px 24px; border-radius: 5px; }}
        QMenu::item:selected {{ background: {hover}; }}
        QToolTip {{
            background: {card}; color: {text}; border: 1px solid {edge}; padding: 5px 7px;
        }}
        QScrollArea, QWidget#page {{ background: transparent; border: 0; }}
        QScrollBar:vertical {{ width: 8px; background: transparent; margin: 2px 0; }}
        QScrollBar::handle:vertical {{ background: {edge}; border-radius: 4px; min-height: 30px; }}
        QScrollBar::handle:vertical:hover {{ background: {dim}; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar:horizontal {{ height: 8px; background: transparent; }}
        QScrollBar::handle:horizontal {{ background: {edge}; border-radius: 4px; min-width: 30px; }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    """)


def setup_font(app):
    font = QFont("Segoe UI Variable", 10)
    font.setFamilies(["Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", "Noto Sans CJK SC", "sans-serif"])
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
