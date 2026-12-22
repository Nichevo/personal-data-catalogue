"""Version 2.34: the bugs a full review of 2.9 to 2.33 found. One test for each."""
import copy
import csv
import io
import json
import re
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
from conftest import FAKE_DB, SRC
from test_pacing import FakeConn, no_wait  # noqa: F401
from test_v29_change_tracking import HEADER, PLANT, tracked  # noqa: F401
from test_v221_ml_opportunities import GR, _lead, sc  # noqa: F401

from pdcat import changes, curation, gitinfo, gold, growth, mlopps, mlquality, pacing, profilerules, trackers
from pdcat.profiling import sql_aggregates
from pdcat.review import _odd_values as odd_values
from pdcat.scan_files import scan_folder
from pdcat.scan_sqlserver import ingest, run_queue
from pdcat.store import Catalogue, in_parts, now
from pdcat.textclean import date_text

SALES = "sql://warehouse/forecastdb/dbo.salesdaily"
STORE = "sql://warehouse/forecastdb/dbo.store"


def _rows(cat: Catalogue, sql: str, *params) -> list[tuple]:
    return [tuple(r) for r in cat.conn.execute(sql, params)]


# ---- values kept in profiles ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, wanted", [
    ("Nov  1 2026 12:00AM", "2026-11-01"), ("Dec 31 9999 12:00AM", "9999-12-31"),
    ("Nov 11 2026  2:05PM", "2026-11-11 14:05:00"), ("2026-11-01 00:00:00", "2026-11-01"),
    ("2026-11-01 08:30:00", "2026-11-01 08:30:00"), ("Nova 1", "Nova 1"), ("", "")])
def test_dates_sql_server_writes_in_words_are_kept_as_dates(text, wanted):
    assert date_text(text) == wanted


def test_datetime_ranges_are_asked_for_in_a_form_that_sorts():
    sql = sql_aggregates("dbo", "T", [(0, {"name": "Changed", "data_type": "datetime"}),
                                      (1, {"name": "Day", "data_type": "date"})])
    assert re.search(r"CONVERT\(nvarchar\(200\), MAX\(\[Changed\]\), 120\)", sql)


def test_an_older_catalogue_is_put_right_once(catalogue):
    with catalogue.conn:
        catalogue.conn.execute(
            "INSERT OR REPLACE INTO profiles (asset_key, column_name, row_count, null_count, distinct_count, min_value, "
            "max_value, profiled_at) VALUES (?, 'Changed', 5, 0, 5, 'Jan  3 2024 12:00AM', 'Nov  1 2026  9:15AM', ?)",
            (SALES, now()))
        catalogue.conn.execute(
            "INSERT INTO profile_history (asset_key, column_name, at, row_count, min_value, max_value) VALUES "
            "(?, 'Units', ?, 5, '1', '9')", (SALES, now()))
        catalogue.conn.execute("INSERT INTO scan_counts (at, source, what, n) VALUES (?, 'gone', 'kind:table', 7)",
                               ("2026-01-05T00:00:00+00:00",))
        catalogue.conn.execute("INSERT OR REPLACE INTO column_info (asset_key, column_name, sensitive) VALUES "
                               "(?, 'Units', 1)", (SALES,))
        catalogue.conn.execute("DELETE FROM settings WHERE key = 'stored_values_version'")
    path = catalogue.path
    catalogue.close()
    with Catalogue(path) as cat:
        assert _rows(cat, "SELECT min_value, max_value FROM profiles WHERE column_name = 'Changed'") == [
            ("2024-01-03", "2026-11-01 09:15:00")]
        assert _rows(cat, "SELECT min_value, max_value FROM profile_history WHERE column_name = 'Units'") == [
            (None, None)]
        assert _rows(cat, "SELECT n FROM scan_counts WHERE source = 'gone' ORDER BY at DESC LIMIT 1") == [(0,)]


def test_making_a_column_sensitive_clears_its_kept_history_and_tracker_keys(tracked):  # noqa: F811
    cat, _, key = tracked
    trackers.read_changes(cat, key)
    assert _rows(cat, "SELECT COUNT(*) FROM tracker_keys") != [(0,)]
    with cat.conn:
        cat.conn.execute("INSERT OR REPLACE INTO profile_history (asset_key, column_name, at, row_count, min_value, "
                         "max_value) VALUES (?, 'PlantID', ?, 5, 'P1', 'P9')", (key, now()))
    curation.set_column_info(cat, key, "PlantID", sensitive=True)
    assert _rows(cat, "SELECT min_value, max_value FROM profile_history WHERE column_name = 'PlantID'") == [(None, None)]
    assert _rows(cat, "SELECT COUNT(*) FROM tracker_keys") == [(0,)]


def test_a_no_end_date_is_not_a_date_that_stopped_moving(catalogue):
    with catalogue.conn:
        for at, rows in (("2026-10-01T00:00:00+00:00", 100), ("2026-11-01T00:00:00+00:00", 200)):
            for col, top in (("ValidTo", "9999-12-31"), ("Loaded", "2026-09-30")):
                catalogue.conn.execute(
                    "INSERT INTO profile_history (asset_key, column_name, at, row_count, null_count, distinct_count, "
                    "min_value, max_value) VALUES (?, ?, ?, ?, 0, 9, '2020-01-01', ?)", (SALES, col, at, rows, top))
    stayed = [d["column"] for d in growth.profile_drift(catalogue) if "stayed" in d["detail"]]
    assert stayed == ["Loaded"]


def test_future_dates_are_told_from_ones_without_an_end():
    p = {"row_count": 10, "null_count": 0, "distinct_count": 5, "min_value": "2020-01-01", "data_type": "datetime"}
    soon = (date.today() + timedelta(days=90)).isoformat()
    found = odd_values([{**p, "column_name": "Planned", "max_value": soon},
                        {**p, "column_name": "ValidTo", "max_value": "9999-12-31"},
                        {**p, "column_name": "Changed", "max_value": "Nov  1 2020 12:00AM"}])
    assert found == [f"Planned has future dates (max {soon})"]


# ---- the profiling queue -------------------------------------------------------------------------------

def test_a_run_takes_the_tables_that_waited_longest(catalogue, no_wait):  # noqa: F811
    pacing.request_profiles(catalogue, [SALES, STORE], approve=True)
    with catalogue.conn:   # the one last by name has waited a week
        catalogue.conn.execute("UPDATE profile_queue SET requested_at = '2026-01-01T00:00:00+00:00' WHERE asset_key = ?",
                               (STORE,))
    result = run_queue(catalogue, [SRC], progress=lambda *_: None, connector=lambda s, d: FakeConn(), max_tables=1)
    assert result["done"] == 1 and result["left"] == 1 and "limit of 1" in result["stopped"]
    assert pacing.queue_state(catalogue, STORE) == "done" and pacing.queue_state(catalogue, SALES) == "approved"


def test_a_scheduled_run_has_its_own_limit(catalogue):
    assert pacing.scheduled_limit(catalogue) == 25
    catalogue.set_setting("sql_max_tables_scheduled", 800)
    assert pacing.scheduled_limit(catalogue) == 800
    assert pacing.settings(catalogue)["sql_max_tables_per_run"] == 25


def test_removing_a_source_takes_its_queue_and_counts_along(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "a.csv").write_text("x\n1\n")
    with Catalogue(tmp_path / "c.db") as cat:
        cat.add_folder("data", str(folder), True)
        scan_folder(cat, "data", folder)
        growth.record_scan(cat, "data")
        with cat.conn:
            cat.conn.execute("INSERT INTO profile_queue (asset_key, state, requested_at) VALUES "
                             "('files://data/a.csv', 'approved', ?)", (now(),))
        cat.remove_folder("data")
        assert _rows(cat, "SELECT COUNT(*) FROM profile_queue") == [(0,)]
        last = {}
        for what, n in _rows(cat, "SELECT what, n FROM scan_counts ORDER BY at, rowid"):
            last[what] = n
        assert last and set(last.values()) == {0}


# ---- change trackers -----------------------------------------------------------------------------------

def test_sql_tracker_queries_never_group_by_a_constant():
    asset = {"name": "dbo.PlantLog", "attrs": {"schema": "dbo", "object": "PlantLog"}}
    long = {"layout": "long", "date": None, "table": None, "column": "ColumnName", "label": "FieldName",
            "before": "Old", "after": "New", "key": "PlantID", "operation": None}
    for shape in (long, {**long, "date": "ChangeDate"}, {**long, "table": "Tbl"}):
        for _, q in trackers.sql_queries(asset, shape, None):
            groups = re.search(r"GROUP BY (.*?)(?: ORDER BY|$)", q).group(1)
            assert "N''" not in groups and "NULL AS date" not in groups and "[ColumnName]" in groups
    wide = {**long, "layout": "wide", "column": None, "label": None, "before": None, "after": None, "key": None}
    [(_, q)] = [x for x in trackers.sql_queries(asset, wide, None) if x[0] == "change counts"]
    assert "GROUP BY" not in q     # one row for the whole table: nothing to group by
    [(_, q)] = [x for x in trackers.sql_queries(asset, {**wide, "date": "At"}, None) if x[0] == "change counts"]
    assert q.endswith("GROUP BY CONVERT(date, [At])")


def _days(cat: Catalogue) -> set[str]:
    return {r[0] for r in _rows(cat, "SELECT DISTINCT day FROM tracker_counts")}


def _tracker(cat: Catalogue, tmp_path: Path, dates: list[str]) -> tuple[Path, str]:
    folder = tmp_path / "log"
    folder.mkdir()
    path = folder / "ChangesX_TABLEPlant.csv"
    path.write_text(HEADER + "".join(f"P1,STATUS,A,B,Status,TABLEPlant,{d}\n" for d in dates))
    scan_folder(cat, "log", folder)
    trackers.detect(cat)
    return path, "files://log/ChangesX_TABLEPlant.csv"


def test_a_file_is_read_one_way_round_whatever_order_its_dates_are_in(catalogue, tmp_path, monkeypatch):
    # the date that shows it is day first comes after more rows than are read at a time
    monkeypatch.setattr(trackers, "CHUNK_ROWS", 3)
    path, key = _tracker(catalogue, tmp_path, ["03/11/2025", "04/11/2025", "05/11/2025", "06/11/2025", "28/11/2025"])
    trackers.read_changes(catalogue, key)
    assert _days(catalogue) == {"2025-11-03", "2025-11-04", "2025-11-05", "2025-11-06", "2025-11-28"}


def test_month_first_dates_are_read_month_first(catalogue, tmp_path):
    _, key = _tracker(catalogue, tmp_path, ["03/11/2025", "03/28/2025 14:05"])
    trackers.read_changes(catalogue, key)
    assert _days(catalogue) == {"2025-03-11", "2025-03-28"}


def test_dates_that_could_be_either_dont_end_up_in_the_future():
    today = date.today()
    month, day = (today.month, 1) if today.month != 1 else (1, 2)
    text = pd.Series([f"{month:02d}/{day:02d}/{today.year}", f"{month:02d}/{day:02d}/{today.year - 1}"])
    if date(today.year, day, month) > today + timedelta(days=1):   # read day first it would be later this year
        assert trackers._likely_order(text) == "month"
    assert trackers._likely_order(pd.Series(["03/11/2020"])) == "day"


def test_when_the_way_round_becomes_clear_the_file_is_read_again(catalogue, tmp_path):
    path, key = _tracker(catalogue, tmp_path, ["03/05/2025", "04/05/2025"])
    trackers.read_changes(catalogue, key)
    assert _days(catalogue) == {"2025-05-03", "2025-05-04"}
    with path.open("a") as f:
        f.write("P1,STATUS,A,B,Status,TABLEPlant,04/28/2025\n")
    trackers.read_changes(catalogue, key)
    assert _days(catalogue) == {"2025-03-05", "2025-04-05", "2025-04-28"}


def test_a_date_in_the_future_doesnt_stop_new_changes_being_read(catalogue, tmp_path):
    path, key = _tracker(catalogue, tmp_path, ["2026-10-01", "9999-12-31"])
    trackers.read_changes(catalogue, key)
    assert _rows(catalogue, "SELECT read_upto FROM tracker_info") == [("2026-10-01",)]
    with path.open("a") as f:
        f.write("P1,STATUS,B,C,Status,TABLEPlant,2026-10-05\n")
    trackers.read_changes(catalogue, key)
    assert "2026-10-05" in _days(catalogue)
    with catalogue.conn:   # kept that way by an older version
        catalogue.conn.execute("UPDATE tracker_info SET read_upto = '9999-12-31'")
        catalogue.conn.execute("DELETE FROM tracker_counts WHERE day = '2026-10-05'")
    trackers.read_changes(catalogue, key)
    assert "2026-10-05" in _days(catalogue)


# ---- the change feed -----------------------------------------------------------------------------------

@pytest.mark.parametrize("change, detail, column", [
    ("column added", "Order Qty decimal(18, 2)", "Order Qty"), ("column retyped", "Order Qty int → bigint", "Order Qty"),
    ("column removed", "order date date", "order date"), ("column added", "Loaded timestamp[us, tz=UTC]", "Loaded"),
    ("column added", "Plant dbo.PlantCode", "Plant"), ("row count", "1 → 2", "")])
def test_column_names_with_spaces_are_read_whole(change, detail, column):
    assert changes._column_of({"change": change, "detail": detail}) == column


def test_git_times_are_kept_in_utc_like_every_other():
    assert gitinfo._utc("2026-11-03T09:00:00+13:00") == "2026-11-02T20:00:00+00:00"
    assert gitinfo._utc("not a time") == "not a time"


def test_emptied_folders_and_kinds_stop_being_counted(tmp_path):
    folder = tmp_path / "data"
    (folder / "old").mkdir(parents=True)
    (folder / "old" / "a.csv").write_text("x\n1\n")
    (folder / "b.csv").write_text("x\n1\n")
    with Catalogue(tmp_path / "c.db") as cat:
        scan_folder(cat, "data", folder)
        with cat.conn:
            cat.conn.execute("UPDATE scan_counts SET at = '2026-10-01T00:00:00+00:00'")
        (folder / "old" / "a.csv").unlink()
        scan_folder(cat, "data", folder)
        old = "SELECT n FROM scan_counts WHERE what = 'folder:old' ORDER BY at"
        assert _rows(cat, old) == [(1,), (0,)]
        scan_folder(cat, "data", folder)
        growth.record_scan(cat, "data", "2027-01-01T00:00:00+00:00")
        assert _rows(cat, old) == [(1,), (0,)]     # said once, not after every scan
        files = [r["items"] for r in growth.catalogue_series(cat) if r["kind"] == "data_file"]
        assert files[0] == 2 and files[-1] == 1


# ---- names that look alike ----------------------------------------------------------------------------

def _two_tables(cat: Catalogue, a: str, b: str) -> tuple[str, str]:
    db = copy.deepcopy(FAKE_DB)
    for t in (a, b):
        db["objects"].append({"schema_name": "dbo", "object_name": t, "object_type": "U ", "row_count": 1,
                              "description": None, "definition": None})
    with cat.scan(SRC.name):
        ingest(cat, SRC, "ForecastDB", db)
    return tuple(f"sql://warehouse/forecastdb/dbo.{t.lower()}" for t in (a, b))


def test_an_underscore_in_a_name_matches_only_itself(catalogue):
    under, letter = _two_tables(catalogue, "STOCK_A", "STOCKXA")
    catalogue.add_note(f"{letter}#Qty", "comment", "only about the other table")
    assert catalogue.notes(under) == [] and len(catalogue.notes(letter)) == 1
    from pdcat.knowledge import _resolve_tables
    assert _resolve_tables(catalogue, ["dbo.STOCK_A"]) == [under]


def test_keys_of_a_database_with_a_similar_name_stay(catalogue):
    from pdcat.relationships import ingest_keys
    with catalogue.conn:
        catalogue.conn.execute("INSERT INTO relationships (src_key, src_columns, dst_key, dst_columns, how, state) VALUES "
                               "('sql://warehouse/dw-1/dbo.a', 'x', 'sql://warehouse/dw-1/dbo.b', 'x', 'fk', 'declared')")
    ingest_keys(catalogue, "warehouse", "DW_1", [])
    assert _rows(catalogue, "SELECT COUNT(*) FROM relationships WHERE how = 'fk' AND src_key LIKE '%dw-1%'") == [(1,)]


def test_a_schema_filled_in_by_code_still_finds_its_table(catalogue):
    assert [c["key"] for c in catalogue.match_table("{}.store")] == [STORE]
    assert [c["key"] for c in catalogue.match_table("{}.dbo.store")] == [STORE]


def test_register_entry_is_found_for_names_outside_plain_letters(catalogue):
    from pdcat.register import for_report
    key = "pbi://reports/Überblick_1.pbix"
    with catalogue.conn:
        for k, report in (("register://a", "pbi://reports/ÜberblickX1.pbix"), ("register://b", key)):
            catalogue.conn.execute("INSERT INTO assets (key, kind, name, source, attrs, status, first_seen, last_seen) "
                                   "VALUES (?, 'report_ref', 'r', 'register', ?, 'active', ?, ?)",
                                   (k, json.dumps({"report": report}), now(), now()))
    assert for_report(catalogue, key)["key"] == "register://b"


# ---- gold standards, SQL library ----------------------------------------------------------------------

def test_filters_keep_between_and_quoted_words_together():
    got = gold.filters("SELECT * FROM s WHERE d BETWEEN '2026-01-01' AND '2026-02-01' AND name = 'salt and pepper' "
                       "AND (plant = 'P1' OR plant = 'P2') AND year(d) = 2026")
    assert got == ["d between '2026-01-01' and '2026-02-01'", "name = 'salt and pepper'",
                   "plant = 'p1' or plant = 'p2'", "year(d) = 2026"]


def test_building_the_sql_library_leaves_the_catalogue_free_to_save(catalogue, monkeypatch):
    from pdcat import sqllibrary, sqlparser
    with catalogue.conn:
        catalogue.conn.execute("DELETE FROM sql_queries")
    real = sqlparser.analyse

    def reading(sql, exact=True):
        assert not catalogue.conn.in_transaction     # the app can save while queries are being read
        return real(sql, exact=exact)
    monkeypatch.setattr(sqlparser, "analyse", reading)
    assert sqllibrary.build_library(catalogue) > 0


# ---- ML opportunities ---------------------------------------------------------------------------------

def test_shares_are_of_the_rows_the_common_values_came_from():
    p = {"row_count": 2_000_000, "null_count": 0, "distinct_count": 2, "top_values": json.dumps([["0", 9_000], ["1", 1_000]]),
         "method": "whole table for counts and ranges; common values and charts from first 10,000 rows"}
    assert mlquality.placeholder_share(p) == ("0", 0.9)
    assert mlquality.values_base({**p, "null_count": 1_000_000}) == 10_000    # never fewer than were counted
    assert mlquality.values_base({**p, "method": "whole file"}) == 2_000_000


def test_a_split_after_a_deletion_gets_a_letter_of_its_own(sc):  # noqa: F811
    mlopps.refresh(sc)
    uid = _lead(sc)["uid"]
    b, c = mlopps.split(sc, uid), mlopps.split(sc, uid)
    mlopps.delete(sc, b)
    assert mlopps.get(sc, mlopps.split(sc, uid))["variant"] == "Target B"
    assert mlopps.get(sc, mlopps.split(sc, uid))["variant"] == "Target D" and mlopps.get(sc, c)["variant"] == "Target C"


def test_the_data_scientist_pack_shows_zero_blanks_as_zero(sc):  # noqa: F811
    mlopps.refresh(sc)
    uid = _lead(sc)["uid"]
    with zipfile.ZipFile(io.BytesIO(mlopps.export_pack(sc, uid))) as z:
        name = next(n for n in z.namelist() if n.endswith("columns.csv"))
        rows = list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8-sig"))))
    receipt = next(r for r in rows if r["column"] == "ReceiptDate")
    assert receipt["blank"] == "0"


def test_very_long_lists_are_asked_in_parts():
    assert [len(p) for p in in_parts(range(12_000))] == [5000, 5000, 2000]
    assert list(in_parts([])) == []


# ---- the app ------------------------------------------------------------------------------------------

def test_an_edit_never_stays_with_a_row_number():
    pytest.importorskip("streamlit")
    from pdcat.ui.common import edit_key
    df = pd.DataFrame([{"key": "a", "role": "feature", "note": 1}, {"key": "b", "role": "target", "note": 2}])
    first = edit_key("grid", df, ["key", "role"])
    assert edit_key("grid", df.assign(note=9), ["key", "role"]) == first       # nothing you edit changed
    assert edit_key("grid", df.iloc[::-1], ["key", "role"]) != first           # sorted again
    assert edit_key("grid", df.assign(role="date"), ["key", "role"]) != first  # saved
    # every editable table in the app uses it
    ui = Path(__file__).parents[1] / "src" / "pdcat" / "ui"
    for path in ui.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        calls = len(re.findall(r"st\.data_editor\(", text))
        assert text.count("edit_key(") - text.count("def edit_key(") >= calls, path.name


def test_same_named_items_can_be_told_apart_in_a_drop_down():
    pytest.importorskip("streamlit")
    from pdcat.ui.picklabels import distinct_labels
    names = {"pbi://a/stock.pbix": "Stock", "pbi://b/stock.pbix": "Stock", "pbi://b/sales.pbix": "Sales"}
    label = distinct_labels(list(names), names.get)
    assert [label(k) for k in names] == ["Stock · a/stock.pbix", "Stock · b/stock.pbix", "Sales"]
    uids = {"u1": "Purchasing", "u2": "Purchasing", "u3": "Purchasing (2)"}
    label = distinct_labels(["", *uids], lambda u: uids.get(u, "(any)"))
    assert [label(k) for k in ["", *uids]] == ["(any)", "Purchasing", "Purchasing (3)", "Purchasing (2)"]
    assert distinct_labels([["not hashable"]], str)(["x"]) == "['x']"


@pytest.fixture
def app(tracked, monkeypatch):  # noqa: F811
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("PDCAT_DB", str(tracked[0].path))
    app = AppTest.from_file(str(Path(__file__).parents[1] / "src" / "pdcat" / "app.py"), default_timeout=30)
    return app.run()


def test_picking_the_first_of_two_same_named_projects_picks_that_one(app, tracked):  # noqa: F811
    from test_app import goto

    from pdcat import bprojects
    cat = tracked[0]
    bprojects.save_project(cat, "Purchasing")
    with cat.conn:
        cat.conn.execute("INSERT INTO bprojects (uid, name) SELECT 'twin', name FROM bprojects LIMIT 1")
    cat.changed()
    goto(app, "Change tracking")
    box = app.selectbox(key="chg-project")
    uids = [r[0] for r in _rows(cat, "SELECT uid FROM bprojects ORDER BY name")]
    for uid in uids:
        box = app.selectbox(key="chg-project").set_value(uid).run().selectbox(key="chg-project")
        assert not app.exception and box.value == uid


def test_a_saved_view_loads_every_time_and_forgets_what_is_gone(app, tracked):  # noqa: F811
    from test_app import goto
    cat = tracked[0]
    changes.save_view(cat, "Plants", {"text": "plant", "sources": ["changes", "a source that went"], "project": "gone"})
    goto(app, "Change tracking")
    for _ in range(2):
        app.selectbox(key="chg-view").set_value("Plants").run()
        assert not app.exception
        assert app.text_input(key="chg-text").value == "plant"
        assert app.multiselect(key="chg-sources").value == ["changes"] and app.selectbox(key="chg-project").value == ""
        app.text_input(key="chg-text").set_value("").run()
        app.selectbox(key="chg-view").set_value("(none)").run()


def test_profiling_page_warns_when_a_weekly_run_is_too_short(app, tracked):  # noqa: F811
    from test_app import goto
    cat = tracked[0]
    profilerules.set_rule(cat, [SALES, STORE, PLANT], "weekly")
    cat.set_setting(profilerules.RULE_APPROVES, True)
    cat.set_setting("sql_max_tables_per_run", 2)
    goto(app, "Profiling")
    assert not app.exception and any("stops after 2" in w.value for w in app.warning)
    app.button(key="prof-limit-all").click().run()
    assert not app.exception and pacing.scheduled_limit(cat) == 3
    assert not any("stops after" in w.value for w in app.warning)
