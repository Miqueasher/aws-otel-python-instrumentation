# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import check_licenses as c

REPO = Path(__file__).resolve().parents[3]
ALLOWED = c.load_allowed(REPO / ".github" / "allowed-licenses.yml")


def dep(name="pkg", license_="MIT", text="license text"):
    return {
        "Name": name,
        "Version": "1.0",
        "License": license_,
        "LicenseText": text,
        "NoticeText": "UNKNOWN",
        "URL": "https://example.com",
    }


class IsAllowed(unittest.TestCase):
    def test_spdx_and_pip_free_text_names(self):
        for lic in ["Apache-2.0", "MIT License", "Apache Software License", "3-Clause BSD License"]:
            self.assertTrue(c.is_allowed(lic, ALLOWED), lic)

    def test_spdx_expressions(self):
        self.assertTrue(c.is_allowed("Unlicense OR MIT", ALLOWED))  # memchr: one allowed side is enough
        self.assertTrue(c.is_allowed("MIT AND Apache-2.0 WITH LLVM-exception AND (MIT OR Apache-2.0)", ALLOWED))
        self.assertFalse(c.is_allowed("MIT AND GPL-3.0-only", ALLOWED))

    def test_semicolon_joined_classifiers_need_every_part(self):
        self.assertTrue(c.is_allowed("Apache Software License; BSD License", ALLOWED))
        self.assertFalse(c.is_allowed("Apache Software License; GNU General Public License (GPL)", ALLOWED))

    def test_cargo_slash_means_or(self):
        self.assertTrue(c.is_allowed("MIT/Apache-2.0", ALLOWED))  # rustc-demangle
        self.assertFalse(c.is_allowed("GPL-2.0/GPL-3.0", ALLOWED))

    def test_unknown_strings_fail(self):
        self.assertFalse(c.is_allowed("Some Custom License", ALLOWED))

    def test_blank_fails(self):
        for blank in ("", " ", ";", " ; "):
            self.assertFalse(c.is_allowed(blank, ALLOWED), repr(blank))


class Expressions(unittest.TestCase):
    def test_or_needs_one_side_and_needs_every_part(self):
        self.assertTrue(c.is_allowed("GPL-2.0-only OR MIT", ["MIT"]))
        self.assertFalse(c.is_allowed("GPL-2.0-only OR LGPL-2.1-only", ["MIT"]))
        self.assertTrue(c.is_allowed("ISC AND MIT", ["MIT", "ISC"]))
        self.assertFalse(c.is_allowed("GPL-2.0-only AND MIT", ["MIT"]))

    def test_and_binds_tighter_than_or(self):
        self.assertTrue(c.is_allowed("MIT OR GPL-3.0-only AND ISC", ["MIT"]))  # MIT OR (GPL AND ISC)
        self.assertFalse(c.is_allowed("(MIT OR GPL-3.0-only) AND ISC", ["MIT"]))
        self.assertTrue(c.is_allowed("(MIT OR GPL-3.0-only) AND ISC", ["MIT", "ISC"]))

    def test_nested_parentheses(self):
        expr = "((MIT AND (ISC OR GPL-3.0-only)) OR Apache-2.0)"
        self.assertTrue(c.is_allowed(expr, ["MIT", "ISC"]))
        self.assertTrue(c.is_allowed(expr, ["Apache-2.0"]))
        self.assertFalse(c.is_allowed(expr, ["MIT", "GPL-2.0-only"]))

    def test_with_must_match_the_allowlist_entry(self):
        self.assertFalse(c.is_allowed("Apache-2.0 WITH LLVM-exception", ["Apache-2.0"]))
        self.assertTrue(c.is_allowed("Apache-2.0 WITH LLVM-exception", ["Apache-2.0 WITH LLVM-exception"]))
        self.assertFalse(c.is_allowed("Apache-2.0", ["Apache-2.0 WITH LLVM-exception"]))

    def test_ids_ignore_case_but_operators_must_be_upper_case(self):
        self.assertTrue(c.is_allowed("apache-2.0", ["Apache-2.0"]))
        self.assertFalse(c.is_allowed("GPL-3.0-only or MIT", ["MIT"]))

    def test_malformed_fails(self):
        for bad in ("MIT OR", "(MIT", "MIT)", "AND MIT", "MIT ISC"):
            self.assertFalse(c.is_allowed(bad, ["MIT", "ISC"]), bad)

    def test_every_license_string_in_the_committed_file(self):
        # The distinct License strings in attribution/DEPENDENCY_ATTRIBUTION today.
        for lic in [
            "0BSD OR MIT OR Apache-2.0",
            "3-Clause BSD License",
            "Apache Software License",
            "Apache-2.0 OR BSD-2-Clause",
            "Apache-2.0 WITH LLVM-exception",
            "MIT AND Apache-2.0 WITH LLVM-exception AND (MIT OR Apache-2.0)",
            "MIT OR Zlib OR Apache-2.0",
            "MIT/Apache-2.0",
            "Mozilla Public License 2.0 (MPL 2.0)",
            "PSF-2.0",
            "Unicode-3.0",
            "Unlicense OR MIT",
        ]:
            self.assertTrue(c.is_allowed(lic, ALLOWED), lic)

    def test_baseline_licenses_count_as_allowed(self):
        allowed = c.load_allowed_text("allow-licenses:\n  - MIT\nbaseline-licenses:\n  # pkg\n  - Unicode-3.0\n")
        self.assertEqual(allowed, ["MIT", "Unicode-3.0"])

    def test_comments_inside_the_list_are_skipped(self):
        allowed = c.load_allowed_text("allow-licenses:\n  - MIT\n  # note\n  - Unicode-3.0\n")
        self.assertEqual(allowed, ["MIT", "Unicode-3.0"])


class Main(unittest.TestCase):
    def run_main(self, deps, warn_unknown=False):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, "DEPENDENCY_ATTRIBUTION")
            path.write_text(json.dumps(deps), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = c.main(REPO / ".github" / "allowed-licenses.yml", path, warn_unknown)
        return code, out.getvalue()

    def test_disallowed_and_unknown_fail(self):
        code, out = self.run_main([dep("a", "GPL-3.0-only"), dep("b", "MIT", "UNKNOWN")])
        self.assertEqual(code, 1)
        self.assertIn("::error::license needs approval: a 1.0 GPL-3.0-only https://example.com", out)
        self.assertIn("::error::unknown license or license text: b 1.0 MIT https://example.com", out)

    def test_warn_unknown_keeps_exit_code(self):
        code, out = self.run_main([dep("b", "UNKNOWN")], warn_unknown=True)
        self.assertEqual(code, 0)
        self.assertIn("::warning::unknown license or license text: b 1.0 UNKNOWN https://example.com", out)

    def test_bom_entries_are_skipped_and_logged(self):
        code, out = self.run_main([dep("x-bom", "UNKNOWN"), dep("x-bom-alpha", "UNKNOWN"), dep("a")])
        self.assertEqual(code, 0)
        self.assertIn("skipped (BOM, no code): x-bom 1.0", out)
        self.assertIn("skipped (BOM, no code): x-bom-alpha 1.0", out)
        self.assertNotIn("::error::", out)

    def test_no_dependencies_fails(self):
        for deps in ([], [dep("x-bom")]):
            code, out = self.run_main(deps)
            self.assertEqual(code, 1)
            self.assertIn("::error::no dependencies found:", out)

    def test_package_under_several_licenses_passes_if_any_is_allowed(self):
        self.assertEqual(self.run_main([dep("a", "GPL-3.0-only"), dep("a", "MIT")])[0], 0)

    def test_weak_copyleft_is_reported_not_failed(self):
        code, out = self.run_main([dep("certifi", "Mozilla Public License 2.0 (MPL 2.0)")])
        self.assertEqual(code, 0)
        self.assertIn("Weak copyleft", out)

    def test_weak_copyleft_free_text_names_are_reported(self):
        for lic in ["MPL 2.0", "EPL 2.0", "Eclipse Public License", "Lesser General Public License", "CDDL + GPLv2"]:
            self.assertTrue(c.SOURCE_AVAILABILITY.search(lic), lic)


if __name__ == "__main__":
    unittest.main()
