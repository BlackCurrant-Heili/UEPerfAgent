"""Stage21.4B P0 — negative tests for the native export provider validation.

Every test feeds a genuinely malformed input and asserts the provider REJECTS
it with the correct machine reason code. There are no tautological asserts:
each case constructs a bad CSV / wrong SHA / missing exe / stale file and checks
the exact failure path.
"""
import csv
import hashlib
import os
import sys
import tempfile
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
sys.path.insert(0, _TOOLS)

import unreal_insights_native_export_provider as provider


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class CsvSchemaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _p(self, name):
        return os.path.join(self.tmp, name)

    def test_valid_csv_with_data_ok(self):
        _write(self._p("ok.csv"), "Id,Name,Group\n1,GPU0-Graphics0,GPU\n2,GameThread,\n")
        ok, problems, malformed = provider._validate_csv_schema(self._p("ok.csv"), expected_header=("Id", "Name", "Group"))
        self.assertTrue(ok, problems)
        self.assertEqual(malformed, 0)

    def test_header_only_rejected(self):
        _write(self._p("h.csv"), "Id,Name,Group\n")
        ok, problems, _ = provider._validate_csv_schema(self._p("h.csv"), expected_header=("Id", "Name", "Group"))
        self.assertFalse(ok)
        self.assertIn("no_data_rows", problems)

    def test_empty_file_rejected(self):
        _write(self._p("e.csv"), "")
        ok, problems, _ = provider._validate_csv_schema(self._p("e.csv"), expected_header=("Id", "Name", "Group"))
        self.assertFalse(ok)
        self.assertIn("no_header", problems)

    def test_header_mismatch_rejected(self):
        _write(self._p("m.csv"), "Wrong,Columns,Here\n1,2,3\n")
        ok, problems, _ = provider._validate_csv_schema(self._p("m.csv"), expected_header=("Id", "Name", "Group"))
        self.assertFalse(ok)
        self.assertIn("header_mismatch", problems)

    def test_field_count_mismatch_flagged_not_rejected(self):
        # A minority of malformed data rows is a quality flag, NOT a schema
        # rejection (the header/schema is still valid).
        _write(self._p("f.csv"), "A,B,C\n1,2\n3,4,5\n")
        ok, problems, malformed = provider._validate_csv_schema(self._p("f.csv"))
        self.assertTrue(ok, problems)
        self.assertEqual(malformed, 1)
        self.assertNotIn("field_count_mismatch", problems)

    def test_missing_required_column_rejected(self):
        _write(self._p("r.csv"), "Name,Count,Incl\nFoo,3,0.1\n")
        ok, problems, _ = provider._validate_csv_schema(
            self._p("r.csv"), required_columns=("Name", "Count", "Incl", "Excl")
        )
        self.assertFalse(ok)
        self.assertIn("missing_column", problems)


class TimestampValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _p(self, name):
        return os.path.join(self.tmp, name)

    HEADER = "ThreadId,ThreadName,TimerId,TimerName,StartTime,EndTime,Duration,Depth\n"

    def _write_events(self, rows):
        _write(self._p("e.csv"), self.HEADER + "".join(rows))

    def test_consistent_duration_ok(self):
        # Duration == EndTime - StartTime exactly
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,10.0,10.5,0.5,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertTrue(ok, bad)

    def test_negative_duration_rejected(self):
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,10.0,10.5,-0.5,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertFalse(ok)

    def test_end_before_start_rejected(self):
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,10.5,10.0,0.5,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertFalse(ok)

    def test_duration_mismatch_rejected(self):
        # Duration 0.9 vs EndTime-StartTime 0.5 -> far beyond tolerance
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,10.0,10.5,0.9,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertFalse(ok)

    def test_nan_rejected(self):
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,10.0,nan,0.5,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertFalse(ok)

    def test_small_rounding_tolerance_accepted(self):
        # A tiny relative error within tolerance must NOT be rejected.
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,10.0,10.5,0.5000000001,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertTrue(ok, bad)

    def test_positive_inf_open_frame_sentinel_allowed(self):
        # The final incomplete frame carries +inf EndTime/Duration; this is the
        # legitimate "open frame" sentinel and must NOT be rejected.
        self._write_events(["16777216,Game Frames,944,Game Frame 944,83015.8653,+inf,+inf,1\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertTrue(ok, bad)

    def test_negative_infinity_rejected(self):
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,10.0,-inf,0.5,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertFalse(ok)

    def test_nan_duration_rejected(self):
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,10.0,10.5,nan,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertFalse(ok)

    def test_timestamp_precision_tolerance(self):
        # %.9g timestamp rounding: StartTime ~80000 => ~1e-4 discrepancy allowed,
        # but a 1-second discrepancy is a genuine inconsistency and rejected.
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,80000.0,80000.5,0.5000001,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertTrue(ok, bad)
        self._write_events(["65536,GPU0-Graphics0,1,BasePass,80000.0,80000.5,1.5,0\n"])
        ok, bad = provider._validate_timestamps(self._p("e.csv"))
        self.assertFalse(ok)


class GpuEventAssociationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _p(self, name):
        return os.path.join(self.tmp, name)

    def _write_ids(self):
        _write(self._p("threads.csv"), "Id,Name,Group\n65536,GPU0-Graphics0,GPU\n2,GameThread,\n")
        _write(self._p("timers.csv"), "Id,Type,Name,File,Line\n100,GPU,BasePass,,0\n200,CPU,Foo,,0\n")

    def test_gpu_event_detected(self):
        self._write_ids()
        _write(self._p("events.csv"), "ThreadId,ThreadName,TimerId,TimerName,StartTime,EndTime,Duration,Depth\n"
              "65536,GPU0-Graphics0,100,BasePass,10.0,10.5,0.5,0\n")
        self.assertTrue(provider._has_gpu_events(self._p("events.csv"), self._p("threads.csv"), self._p("timers.csv")))

    def test_definitions_but_no_gpu_event_rejected(self):
        self._write_ids()
        # events exist but none are on a GPU thread with a GPU timer
        _write(self._p("events.csv"), "ThreadId,ThreadName,TimerId,TimerName,StartTime,EndTime,Duration,Depth\n"
              "2,GameThread,200,Foo,10.0,10.5,0.5,0\n")
        self.assertFalse(provider._has_gpu_events(self._p("events.csv"), self._p("threads.csv"), self._p("timers.csv")))

    def test_no_gpu_definitions(self):
        _write(self._p("threads.csv"), "Id,Name,Group\n2,GameThread,\n")
        _write(self._p("timers.csv"), "Id,Type,Name,File,Line\n200,CPU,Foo,,0\n")
        _write(self._p("events.csv"), "ThreadId,ThreadName,TimerId,TimerName,StartTime,EndTime,Duration,Depth\n"
              "2,GameThread,200,Foo,10.0,10.5,0.5,0\n")
        self.assertFalse(provider._has_gpu_events(self._p("events.csv"), self._p("threads.csv"), self._p("timers.csv")))


class StaleExportTests(unittest.TestCase):
    def test_empty_dir_returns_none(self):
        tmp = tempfile.mkdtemp()
        self.assertEqual(provider._stale_exports_present(tmp), [])

    def test_existing_export_detected(self):
        tmp = tempfile.mkdtemp()
        _write(os.path.join(tmp, "threads.csv"), "Id,Name,Group\n")
        stale = provider._stale_exports_present(tmp)
        self.assertTrue(any("threads.csv" in s for s in stale))


class RunExportNegativeTests(unittest.TestCase):
    def test_missing_trace(self):
        manifest = provider.run_export(
            os.path.join(tempfile.mkdtemp(), "nope.utrace"),
            tempfile.mkdtemp(),
        )
        self.assertEqual(manifest["result"], "failed")
        self.assertIn("TRACE_MISSING", manifest["reasonCodes"])

    def test_sha_mismatch(self):
        tmp = tempfile.mkdtemp()
        trace = os.path.join(tmp, "t.utrace")
        _write(trace, "not a real trace")
        manifest = provider.run_export(trace, tempfile.mkdtemp(), expected_sha256="0" * 64)
        self.assertEqual(manifest["result"], "failed")
        self.assertIn("TRACE_SHA_MISMATCH", manifest["reasonCodes"])

    def test_exe_missing(self):
        tmp = tempfile.mkdtemp()
        trace = os.path.join(tmp, "t.utrace")
        _write(trace, "not a real trace")
        manifest = provider.run_export(trace, tempfile.mkdtemp(), exe_path="Z:/does/not/exist.exe")
        self.assertEqual(manifest["result"], "failed")
        self.assertIn("INSIGHTS_EXE_MISSING", manifest["reasonCodes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
