"""Run every shipped test suite and report one combined result.

    python3 tests/run_all.py        (from the app root)
    py tests\\run_all.py            (on Mohamed's Windows PC)

Runs, in order:
  1. tests/test_business.py  — stdlib unittest (FEFO, unit conversion,
     shift/drawer, credit limits, partial payments, PIN header-only,
     PWA routes, cert resolution).
  1b. tests/test_master_data_v641.py — v6.41 master data (item places,
     dosage master) and invoice money (percent / extra discount, wallet).
  1c. tests/test_estock_ui_b1.py — v6.41 the same features inside the real
     window (off-screen): place column + filter, POS sale with percent +
     extra + wallet, receipt lines, underpaid cash still refused.
  2. tests/test_v57.py       — legacy check-style suite from the v5.7
     business-logic review (kept as-is, paths adapted to the app root).
  3. tests/test_v58.py       — legacy check-style suite from the v5.8
     staged-deletion work (kept as-is, paths adapted).
  4. tests/test_server_v57.py — legacy HTTP check-style suite for the
     mobile server (kept as-is, paths adapted).
  5. tests/test_lazy_tabs.py — static contract for lazy/prebuilt tabs.
  6. tests/test_low_stock_full.py — v6.32: the shortage list covers the
     whole catalog, not just the first 10,000 drugs.
  7. tests/test_theme_apply.py — v6.33: a theme switch restyles once, lazily,
     and does not repolish the whole window or rebuild every table.
 11. tests/test_rtl_layout.py — v6.38: RTL layout smoke test (login width and
     hidden subtitles, LTR input fields, no clipped table headers/minimum
     widths, dashboard card title-right/value-left, toast centred on top).
 10. tests/test_price_cells.py — v6.37: price cells show the whole amount
     (currency lives in the header) and keep a width that fits it.
  9. tests/test_python_sources.py — every tracked .py must parse (a leaked
     markdown fence / HTML escaping once disabled the search index silently).
  8. tests/test_search_speed.py — v6.36: the search index is built in the
     background and no query (including a misspelled one) blocks the UI.

Exit 0 only if ALL suites pass. The legacy suites are NOT unittest
modules (they run checks at import time), so they are executed as
subprocesses, never through unittest discovery.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)


def run(name, cmd):
    print("\n===== %s =====" % name)
    print("  $ %s" % " ".join(cmd))
    r = subprocess.run(cmd, cwd=APP)
    print("  -> exit %d" % r.returncode)
    return r.returncode


def main():
    results = []
    results.append(("test_business.py (unittest)", run(
        "test_business.py (unittest)",
        [sys.executable, "-m", "unittest", "discover",
         "-s", "tests", "-p", "test_business.py", "-v"])))
    # v6.41: master data (places, dosages) and the invoice money fields
    results.append(("test_master_data_v641.py (unittest)", run(
        "test_master_data_v641.py (unittest)",
        [sys.executable, "-m", "unittest", "discover",
         "-s", "tests", "-p", "test_master_data_v641.py", "-v"])))
    results.append(("test_estock_ui_b1.py (unittest)", run(
        "test_estock_ui_b1.py (unittest)",
        [sys.executable, "-m", "unittest", "discover",
         "-s", "tests", "-p", "test_estock_ui_b1.py", "-v"])))
    # v6.58: the v6.4x/v6.5x batches had tests that never ran here
    for name in ("test_units_v642.py", "test_export_v643.py",
                 "test_reports_v644.py", "test_fit_v645.py",
                 "test_updater_v646.py", "test_icons_v647.py",
                 "test_cashier_v649.py", "test_pos_enter_v650.py",
                 "test_cart_fit_v652.py", "test_pin_v653.py",
                 "test_pos_layout_v655.py", "test_text_colour_v656.py",
                 "test_datetime_format_v657.py", "test_toolbar_v658.py",
                 "test_terms_v659.py", "test_empty_v660.py",
                 "test_reports_fit_v661.py", "test_expiry_v662.py",
                 "test_credit_v663.py", "test_shiftcount_v665.py",
                 "test_labels_v666.py",
                 "test_securebackup_v667.py", "test_delivery_v669.py",
                 "test_delivery_v670.py", "test_delivery_v672.py",
                 "test_delivery_v673.py",
                 "test_delivery_v674.py",
                 "test_delivery_v675.py",
                 "test_delivery_v676.py",
                 "test_dialog_v677.py",
                 "test_dialog_v679.py",
                 "test_headings_v680.py",
                 "test_delivery_v681.py",
                 "test_security_v682.py",
                 "test_security_v683.py",
                 "test_updater_v683.py",
                 "test_errors_v683.py",
                 "test_web_v684.py",
                 "test_suggest_v686.py",
                 "test_security_v687.py",
                 "test_security_v688.py",
                 "test_security_v689.py",
                 "test_security_v690.py",
                 "test_licence_v691.py",
                 "test_licence_v692.py",
                 "test_licence_v693.py",
                 "test_security_v694.py",
                 "test_security_v695.py",
                 "test_licence_v696.py",
                 "test_delivery_v697.py",
                 "test_backup_v698.py",
                 "test_delivery_v699.py",
                 "test_edit_pct_v700.py",
                 "test_delivery_v701.py",
                 "test_print_v702.py",
                 "test_shift_money_v703.py",
                 "test_prepaid_refund_v704.py",
                 "test_reports_v705.py",
                 "test_dialogs_v706.py",
                 "test_pos_layout_v707.py",
                 "test_backup_v708.py",
                 "test_print_wording_v709.py",
                 "test_delivery_v710.py",
                 "test_race_v711.py",
                 "test_scale_v712.py", "test_health_v713.py",
                 "test_corrupt_v714.py",
                 "test_print_wording_v709.py", "test_restore_v715.py",
                 "test_replace_v716.py",
                 "test_admin_guard_v717.py",
                 "test_audit_chain_v718.py",
                 "test_no_default_pw_v719.py",
                 "test_pin_v720.py",
                 "test_schema_guard_v721.py",
                 "test_attendance_v722.py",
                 "test_branch_scope_v723.py",
                 "test_shift_roster_v724.py",
                 "test_adopt_stock_v725.py",
                 "test_role_guard_v726.py",
                 "test_admin_surface_v727.py",
                 "test_attendance_totals_v728.py",
                 "test_dashboard_refresh_v731.py",
                 "test_screen_failed_v732.py",
                 "test_cashier_return_v733.py",
                 "test_attendance_shift_v734.py",
                 "test_email_report.py",
                 "test_diagnostics_v736.py",
                 "test_drive_backup_v737.py",
                 "test_driver_dispatch_v738.py",
                 "test_delivery_v739.py",
                 "test_driver_branch_v740.py",
                 "test_first_run_v741.py",
                 "test_tab_speed_v742.py",
                 "test_remote_help_v743.py",
                 "test_admin_reset_v744.py"):
        results.append((name + " (unittest)", run(
            name + " (unittest)",
            [sys.executable, "-m", "unittest", "discover",
             "-s", "tests", "-p", name, "-v"])))
    for name in ("test_v57.py", "test_v58.py", "test_server_v57.py",
                 "test_v68_harmony.py", "test_lazy_tabs.py",
                 "test_low_stock_full.py", "test_theme_apply.py",
                 "test_search_speed.py", "test_python_sources.py",
                 "test_price_cells.py", "test_rtl_layout.py"):
        results.append((name, run(name, [sys.executable,
                                         os.path.join("tests", name)])))
    print("\n===== SUMMARY =====")
    failed = [n for n, c in results if c != 0]
    for n, c in results:
        print("  %s: %s" % ("PASS" if c == 0 else "FAIL", n))
    if failed:
        print("FAILED: %s" % ", ".join(failed))
        return 1
    print("ALL SUITES PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
