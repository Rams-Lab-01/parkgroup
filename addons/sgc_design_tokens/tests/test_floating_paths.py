"""Regression guard for the floating-paths background animation.

Failure modes this pins (dev note, 2026-10-04):
  * an inline ``stroke-dasharray`` on a <path> beats the stylesheet, so the
    shortened-streak override silently never applied;
  * a dash period (2000) longer than the real path length (~1340-1580) left the
    streak off-path for part of each loop, which read as flicker/pop-in.

Pure stdlib + files, so it runs standalone:
    python -m unittest sgc_design_tokens.tests.test_floating_paths
and is also collected by Odoo's runner (tag ``sgc_design_tokens``).
"""
import os
import re
import unittest
import xml.etree.ElementTree as ET

try:
    from odoo.tests import tagged
except ImportError:  # standalone run without Odoo on the path
    def tagged(*_tags):
        return lambda cls: cls

MODULE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIEW = os.path.join(MODULE, "views", "frontend_floating_paths.xml")
CSS = os.path.join(MODULE, "static", "src", "css", "04_floating_paths.css")
PATH_LENGTH = 1000


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _local(el):
    return el.tag.split("}")[-1]


def _svg():
    for el in ET.parse(VIEW).getroot().iter():
        if _local(el) == "svg":
            return el
    raise AssertionError("floating-paths <svg> missing from view")


def _paths():
    return [p for p in _svg().iter() if _local(p) == "path"]


def _css_rule(css, selector):
    """All declarations of every rule whose selector is exactly ``selector``,
    in source order (comments stripped), so ``re.findall(...)[-1]`` is the
    cascade winner."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    found = re.findall(r"(?:^|(?<=[};]))\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return "\n".join(found)


def _dash():
    found = re.findall(
        r"stroke-dasharray:\s*([\d.]+)[\s,]+([\d.]+)",
        _css_rule(_read(CSS), "#sgc-floating-paths path"),
    )
    assert found, "'#sgc-floating-paths path' must set stroke-dasharray"
    return float(found[-1][0]), float(found[-1][1])


@tagged("post_install", "-at_install", "sgc_design_tokens")
class TestFloatingPaths(unittest.TestCase):

    def test_paths_exist(self):
        self.assertGreater(len(_paths()), 0)

    def test_no_inline_dash_override(self):
        for p in _paths():
            self.assertNotIn(
                "stroke-dasharray", p.get("style", ""),
                "inline stroke-dasharray overrides the stylesheet; set it in CSS only",
            )
            self.assertIsNone(p.get("stroke-dasharray"))

    def test_every_path_is_normalised(self):
        for p in _paths():
            self.assertEqual(
                p.get("pathLength"), str(PATH_LENGTH),
                "every path needs pathLength=%d so dash units are path-relative" % PATH_LENGTH,
            )

    def test_path_endpoints_inside_viewbox(self):
        x0, y0, w, h = (float(v) for v in _svg().get("viewBox").split())
        for p in _paths():
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", p.get("d"))]
            pts = list(zip(nums[0::2], nums[1::2]))
            for x, y in (pts[0], pts[-1]):
                self.assertTrue(
                    x0 <= x <= x0 + w and y0 <= y <= y0 + h,
                    "endpoint (%s,%s) outside viewBox - lines would be clipped" % (x, y),
                )

    def test_dash_never_repeats_inside_path(self):
        dash, gap = _dash()
        self.assertGreaterEqual(gap, PATH_LENGTH, "dash would repeat within the path")
        self.assertLess(dash, PATH_LENGTH / 2, "streak should stay a short sweep")

    def test_keyframes_start_and_end_off_path(self):
        dash, _gap = _dash()
        kf = re.search(r"@keyframes\s+sgc-path-draw\s*\{(.*?)\n\}", _read(CSS), re.S)
        self.assertTrue(kf, "@keyframes sgc-path-draw missing")
        steps = dict(re.findall(r"(\d+%)\s*\{\s*stroke-dashoffset:\s*(-?[\d.]+)", kf.group(1)))
        self.assertEqual(set(steps), {"0%", "100%"}, "keep only start/end keyframes (seamless loop)")
        self.assertGreaterEqual(float(steps["0%"]), dash, "loop start must be fully before the path")
        self.assertLessEqual(float(steps["100%"]), -PATH_LENGTH, "loop end must be fully past the path")

    def test_effect_not_dimmed(self):
        """A layer-level opacity cap (0.35 on 2026-10-04) made the animation
        read as removed. The paths already pulse 0.15-0.45 themselves."""
        css = _read(CSS)
        for op in re.findall(r"opacity:\s*([\d.]+)", _css_rule(css, "#sgc-floating-paths")):
            self.assertGreaterEqual(float(op), 0.9, "do not dim the whole layer")
        dash, _gap = _dash()
        self.assertGreaterEqual(dash, 300, "streak must stay visibly long (design ~1/3 of path)")

    def test_page_bands_do_not_cover_lines(self):
        """Opaque section/footer backgrounds hid the lines below the hero."""
        css = _read(CSS)
        for sel in ('section[style*="#0E1B2D" i]', 'section[style*="#0F172A" i]',
                    "footer#bottom", ".o_footer_copyright"):
            self.assertIn(sel, css, "%s must be listed in the transparent-band rule" % sel)
        block = css[css.index('section[style*="#0E1B2D" i]'):]
        self.assertRegex(block, r"background-color:\s*transparent\s*!important")

    def test_kyc_portal_lets_lines_through(self):
        css = _read(CSS)
        rule = _css_rule(css, "#wrapwrap .o_website_kyc_portal")
        self.assertRegex(rule, r"background:\s*transparent\s*!important")

    def test_shader_disable_is_scoped_not_global(self):
        """The shader off-switch must only apply where the lines exist."""
        css = _read(os.path.join(os.path.dirname(CSS), "05_shader_bg.css"))
        self.assertIn(":root:has(#sgc-floating-paths)", css)
        self.assertNotRegex(css, r"(?m)^:root\s*\{[^}]*--sgc-shader-enabled:\s*0")

    def test_pulse_animates_stroke_opacity_not_group_opacity(self):
        """Animating `opacity` on 36 viewport-sized paths forces an off-screen
        surface per path and makes the lines blink on large windows (measured
        2026-10-04: 95 vs 6 big frame jumps). Must stay stroke-opacity."""
        css = _read(CSS)
        kf = re.search(r"@keyframes\s+sgc-path-opacity\s*\{(.*?)\n\}", css, re.S)
        self.assertTrue(kf, "@keyframes sgc-path-opacity missing")
        self.assertIn("stroke-opacity", kf.group(1))
        self.assertNotRegex(kf.group(1), r"(?<![-\w])opacity\s*:", "do not animate group opacity")
        base = _css_rule(css, "#sgc-floating-paths path")
        self.assertRegex(base, r"(?<![-\w])opacity:\s*1\s*;", "paths must neutralise the legacy opacity attribute")

    def test_layer_stays_behind_content(self):
        rule = _css_rule(_read(CSS), "#sgc-floating-paths")
        z = re.search(r"z-index:\s*(-?\d+)", rule)
        self.assertTrue(z and int(z.group(1)) < 0, "container must use negative z-index")
        self.assertIn("pointer-events: none", rule)


if __name__ == "__main__":
    unittest.main()
