"""Password entry with a momentary reveal button for Wi-Fi and OTA."""

from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton


def password_field(form, title, tooltip):
    field = QLineEdit()
    field.setEchoMode(QLineEdit.EchoMode.Password)
    field.setToolTip(tooltip)
    reveal = QPushButton("Hold to show")
    reveal.setAutoDefault(False)
    reveal.setAccessibleName(f"Hold to show {title}")
    reveal.setToolTip("Hold to read this password. Release to hide it again.")
    reveal.pressed.connect(lambda: field.setEchoMode(QLineEdit.EchoMode.Normal))
    reveal.released.connect(lambda: field.setEchoMode(QLineEdit.EchoMode.Password))
    row = QHBoxLayout()
    row.addWidget(field, 1)
    row.addWidget(reveal)
    form.addRow(title, row)
    return field
