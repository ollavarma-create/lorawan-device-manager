"""Use identical SSID bytes for the credential store and USB provisioning."""

from unicodedata import category

from PySide6.QtWidgets import QLabel


def checked_ssid(text):
    name = text.strip("\r\n")
    for pos, char in enumerate(name, 1):
        if category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"}:
            raise ValueError(f"Remove invisible character U+{ord(char):04X} at position {pos} in the SSID.")
    if not 1 <= len(name.encode("utf-8")) <= 32:
        raise ValueError("SSID must be 1–32 UTF-8 bytes.")
    return name


def ssid_hint(form, field):
    hint = QLabel()
    hint.setWordWrap(True)
    form.addRow("", hint)

    def update(text):
        name = text.strip("\r\n")
        count = len(name.encode("utf-8", errors="replace"))
        notes = [f"{count}/32 UTF-8 bytes"]
        if name != text:
            notes.append("Outer line breaks will be removed.")
        if name != name.strip():
            notes.append("Outer spaces will be preserved.")
        try:
            checked_ssid(text)
        except ValueError as error:
            if text:
                notes.append(str(error))
        hint.setText(" · ".join(notes))

    field.textChanged.connect(update)
    update(field.text())
    return hint
