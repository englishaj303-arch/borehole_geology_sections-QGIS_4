"""The settings file: written and read back, and a damaged or foreign file is refused."""
import copy
import json
import unittest

import _env

config = _env.module("config")


def sample():
    return config.make(
        widgets={"chk_merge": True, "sp_cell": 12.5, "sp_k": 4,
                 "cb_crs": {"text": "S-JTSK (EPSG:5514)", "data": "sjtsk"},
                 "cb_utm_zone": {"text": "33", "data": 33},
                 "cb_dem": {"text": "", "data": None}},
        files={"bh": {"path": "C:/data/Boreholes.csv", "delimiter": ";",
                      "columns": {"name": "Borehole name", "x": "X (northing, latitude)"}},
               "ly": {"path": "C:/data/Layers.csv", "delimiter": None, "columns": {"litho": "Lithology"}}},
        lithologies={"jíl žlutý": {"color": "#a0522d", "grain": "clay", "pattern": "620"},
                     "dirt": {"color": "#3b3b2b", "grain": "silt", "pattern": ""}},
        plugin_version="0.28.0")


class RoundTripTests(unittest.TestCase):
    def test_what_is_written_is_read_back_equal(self):
        s = sample()
        back = config.loads(config.dumps(s))
        for key in ("files", "widgets", "lithologies", "plugin_version"):
            self.assertEqual(back[key], s[key], key)

    def test_czech_text_survives(self):
        back = config.loads(config.dumps(sample()))
        self.assertIn("jíl žlutý", back["lithologies"])

    def test_an_empty_settings_file_is_valid(self):
        back = config.loads(config.dumps(config.make({}, {}, {})))
        self.assertEqual((back["widgets"], back["files"], back["lithologies"]), ({}, {}, {}))

    def test_nan_cannot_be_written(self):
        s = sample()
        s["widgets"]["sp_cell"] = float("nan")
        with self.assertRaises(ValueError):
            config.dumps(s)

    def test_unknown_keys_are_ignored_not_trusted(self):
        data = json.loads(config.dumps(sample()))
        data["something_else"] = {"x": 1}
        data["files"]["bh"]["extra"] = "ignored"
        back = config.loads(json.dumps(data))
        self.assertNotIn("something_else", back)
        self.assertNotIn("extra", back["files"]["bh"])


class RefusedFilesTests(unittest.TestCase):
    def refused(self, mutate):
        data = json.loads(config.dumps(sample()))
        mutate(data)
        with self.assertRaises(ValueError):
            config.loads(json.dumps(data))

    def test_not_json_not_ours_newer(self):
        for text in ("", "{not json", "[]", "null", '{"format": "something else"}', "123"):
            with self.assertRaises(ValueError):
                config.loads(text)
        self.refused(lambda d: d.update(version=config.VERSION + 1))
        self.refused(lambda d: d.update(version="1"))

    def test_too_large(self):
        with self.assertRaises(ValueError):
            config.loads(" " * (config.MAX_BYTES + 1))
        self.refused(lambda d: d["widgets"].update({f"w{i}": 1 for i in range(config.MAX_ITEMS + 1)}))

    def test_bad_widget_values(self):
        self.refused(lambda d: d["widgets"].update(sp_cell=[1, 2]))
        self.refused(lambda d: d["widgets"].update(sp_cell={"nested": {"a": 1}}))
        self.refused(lambda d: d["widgets"].update({"bad name!": 1}))
        self.refused(lambda d: d["widgets"].update({"1abc": 1}))
        self.refused(lambda d: d["widgets"].update(sp_cell=1e30))
        self.refused(lambda d: d["widgets"].update(chk_merge="x" * (config.MAX_TEXT + 1)))
        self.refused(lambda d: d["widgets"].update(cb_crs={"text": "a", "data": "b", "evil": 1}))

    def test_bad_files(self):
        self.refused(lambda d: d.update(files=[]))
        self.refused(lambda d: d["files"].update(bh="a path"))
        self.refused(lambda d: d["files"]["bh"].update(columns=["a"]))
        self.refused(lambda d: d["files"]["bh"]["columns"].update(x=5))
        self.refused(lambda d: d["files"]["bh"].update(path="a\x00b"))

    def test_bad_lithologies(self):
        self.refused(lambda d: d["lithologies"]["dirt"].update(color="red"))
        self.refused(lambda d: d["lithologies"]["dirt"].update(color="#12345"))
        self.refused(lambda d: d["lithologies"].update({"x": "not a dict"}))
        self.refused(lambda d: d["lithologies"]["dirt"].update(pattern="x" * 100))

    def test_valid_colours_with_alpha(self):
        data = json.loads(config.dumps(sample()))
        data["lithologies"]["dirt"]["color"] = "#112233cc"
        self.assertEqual(config.loads(json.dumps(data))["lithologies"]["dirt"]["color"], "#112233cc")


class DoesNotMutateTests(unittest.TestCase):
    def test_loads_returns_a_new_object(self):
        text = config.dumps(sample())
        a, b = config.loads(text), config.loads(text)
        a["widgets"]["chk_merge"] = False
        self.assertTrue(b["widgets"]["chk_merge"])
        self.assertEqual(copy.deepcopy(sample())["widgets"]["chk_merge"], True)


if __name__ == "__main__":
    unittest.main()
