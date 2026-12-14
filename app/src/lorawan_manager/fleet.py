from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .editor import DeviceEditor
from .inventory import Inventory, catalog


class Fleet(QWidget):
    def __init__(self, project, settings):
        super().__init__()
        self.settings = settings
        self.data = catalog(project)
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        folder.mkdir(parents=True, exist_ok=True)
        self.store = Inventory(folder / "devices.sqlite3")
        layout = QVBoxLayout(self)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        new = QPushButton("New device…")
        new.clicked.connect(lambda: self.edit_plan(new=True))
        self.edit = QPushButton("Edit…")
        self.edit.clicked.connect(lambda: self.edit_plan())
        self.clone = QPushButton("Clone…")
        self.clone.clicked.connect(lambda: self.edit_plan(clone=True))
        for button in (new, self.edit, self.clone):
            actions.addWidget(button)
        actions.addStretch()
        sync = QPushButton("ChirpStack connections…")
        sync.clicked.connect(settings.open)
        actions.addWidget(sync)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Device / application", "Hardware or profile", "Power / last seen (UTC)", "Status"])
        self.tree.setColumnWidth(0, 300)
        self.tree.setColumnWidth(1, 240)
        self.tree.setColumnWidth(2, 170)
        self.tree.currentItemChanged.connect(self.selection_changed)
        layout.addWidget(self.tree)
        self.tip = QLabel()
        self.tip.setWordWrap(True)
        self.tip.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.tip)
        settings.inventory_ready.connect(self.update_server)
        self.reload()

    def update_server(self, scope, result):
        self.store.snapshot(scope, result)
        self.reload()

    def reload(self):
        self.tree.clear()
        plans = QTreeWidgetItem(self.tree, ["Local device plans"])
        for identifier, plan in self.store.plans():
            board = self.data["boards"].get(plan["board"], {})
            row = QTreeWidgetItem(plans, [plan["name"], board.get("name", plan["board"]),
                                         plan["power"], "Draft"])
            row.setData(0, Qt.ItemDataRole.UserRole, (identifier, plan))
        for scope, snapshot in self.store.servers().items():
            transport, address, tenant = scope.split("|")
            if self.settings.connections.findData(scope) < 0:
                self.settings.connections.addItem(f"{address} · {tenant} · {transport}", scope)
            root = QTreeWidgetItem(self.tree, [address, tenant, snapshot["updated"], "Snapshot"])
            root.setToolTip(0, f"{transport} · {tenant}")
            for name, app_id in snapshot["applications"]:
                app = QTreeWidgetItem(root, [name])
                for device in snapshot["devices"][app_id]:
                    row = QTreeWidgetItem(app, [device["name"], device["profile"], device["seen"],
                                                "Manager tag" if device["tagged"] else "External"])
                    row.setToolTip(0, device["eui"])
        self.tree.expandAll()
        self.selection_changed()

    def selection_changed(self):
        row = self.tree.currentItem()
        self.selected = row.data(0, Qt.ItemDataRole.UserRole) if row else None
        self.edit.setEnabled(bool(self.selected))
        self.clone.setEnabled(bool(self.selected))
        if self.selected:
            plan = self.selected[1]
            self.tip.setText(f"{plan['sensor']} · {plan['encoding']} · {plan['seconds']} s · "
                             "Local plan. The bench build uses its fixed settings.")
        else:
            self.tip.setText("Open ChirpStack connections and refresh inventory to load registered devices. "
                             "New device works offline. Server snapshots are read-only.")

    def edit_plan(self, new=False, clone=False):
        identifier, plan = (None, None) if new else self.selected
        if plan and (plan["template"] not in self.data["devices"]
                     or plan["board"] not in self.data["boards"]
                     or plan["sensor"] not in self.data["sensors"]
                     or plan["power"] not in self.data["power"]
                     or plan["encoding"] not in self.data["sensors"][plan["sensor"]]["formats"]):
            QMessageBox.warning(self, "Missing template", "Restore the original template before editing this plan.")
            return
        editor = DeviceEditor(self, self.data, self.store.servers(), plan, clone)
        if editor.exec():
            self.store.save(editor.plan, None if clone else identifier)
            self.reload()
