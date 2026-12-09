"""An instrument is declared for visibility, and owes nothing to a target.

`surface.INSTRUMENTS` exists so the fleet's one view can show the workstation's
own utilities beside the targets, stacks and apps (D52, amending D49). It is not a
deployment: nothing observes it, captures it, drifts it or executes it, so the only
things validation can require are the facts a row needs — where it runs, what it
is for, and where it lives.

The map is keyed by name, so "two instruments share a name" is not a state the
declaration can hold. What it can hold is a typo: a `runs_on` naming no target.
"""

import unittest

import surface


class DeclaredInstrumentsTest(unittest.TestCase):
    def test_the_declaration_validates(self):
        surface.validate_instruments()

    def test_each_declared_instrument_says_where_it_runs(self):
        for name, instrument in surface.INSTRUMENTS.items():
            with self.subTest(instrument=name):
                self.assertIn(
                    instrument["runs_on"],
                    {surface.WORKSTATION, *surface.TARGETS},
                    f"{name} runs somewhere the declaration does not name",
                )

    def test_a_generated_declaration_cannot_declare_one(self):
        # `onboard.py` writes `declarations/<slug>.py` from a project manifest, and
        # an instrument is a workstation fact no manifest holds.
        self.assertNotIn("INSTRUMENTS", surface.GENERATED)


class RefusedInstrumentsTest(unittest.TestCase):
    def test_a_runs_on_naming_no_target_is_refused(self):
        with self.assertRaises(surface.InventoryError) as raised:
            surface.validate_instruments(
                {"thing": {"runs_on": "home", "purpose": "p", "source": "s"}}
            )
        self.assertIn("neither", str(raised.exception))

    def test_every_field_is_required(self):
        for field in ("runs_on", "purpose", "source"):
            with self.subTest(field=field):
                entry = {
                    "runs_on": surface.WORKSTATION,
                    "purpose": "what it is for",
                    "source": "~/somewhere",
                }
                del entry[field]
                with self.assertRaises(surface.InventoryError) as raised:
                    surface.validate_instruments({"thing": entry})
                self.assertIn(field, str(raised.exception))

    def test_an_empty_field_is_not_a_declaration(self):
        with self.assertRaises(surface.InventoryError):
            surface.validate_instruments(
                {"thing": {"runs_on": surface.WORKSTATION, "purpose": "  ", "source": "s"}}
            )


if __name__ == "__main__":
    unittest.main()
