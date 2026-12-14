import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from lorawan_manager.inventory import Inventory, catalog, pin_defaults, validate_pins


class InventoryTests(unittest.TestCase):
    def test_board_transition_and_pin_conflicts(self):
        data = catalog(Path(__file__).resolve().parents[1])
        dev = pin_defaults(data, "devkit", "switch")
        solar = pin_defaults(data, "solar", "switch")
        self.assertNotIn("ADC", dev)
        self.assertEqual((solar["ADC"], solar["Ground"]), (34, 32))
        self.assertEqual(validate_pins(solar), "")
        self.assertIn("GPIO32", validate_pins(dict(solar, Sense=32)))
        self.assertIn("output", validate_pins(dict(dev, Sense=35)))

    def test_plans_and_servers_survive_restart(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "devices.db"
            store = Inventory(path)
            source = store.save({"name": "Original"})
            clone = store.save({"name": "Copy"})
            store.save({"name": "Updated copy"}, clone)
            for server in ("one", "two"):
                store.snapshot(server, {"applications": [[server, "same-id"]]})
            store.db.close()
            reopened = Inventory(path)
            self.addCleanup(reopened.db.close)
            self.assertEqual(dict(reopened.plans())[source]["name"], "Original")
            self.assertEqual(dict(reopened.plans())[clone]["name"], "Updated copy")
            self.assertEqual(set(reopened.servers()), {"one", "two"})
