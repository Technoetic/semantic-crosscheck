"""Keep the published evidence links and Antigravity inventory aligned with this checkout."""

import re
import unittest

import pgfixture
from semantic_crosscheck import VERSION

ROOT = pgfixture.ROOT
REPO = "https://github.com/Technoetic/semantic-crosscheck"


class GuideParityTest(unittest.TestCase):
    def test_current_release_downloads(self):
        # The separate dated archive record is intentionally historical.
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split('<a id="development"></a>', 1)[1].split('\n<a id="', 1)[0]
        links = re.findall(r"\]\((https://[^)\s]+/releases/download/[^)\s]+)\)", section)
        assets = ("verification.json", "SHA256SUMS", f"semantic-crosscheck-{VERSION}.zip")
        self.assertCountEqual(links, [f"{REPO}/releases/download/v{VERSION}/{file}" for file in assets])
        self.assertIn(f"| v{VERSION}의 확인 근거 |", section)
        self.assertEqual(re.findall(r"Release-v([0-9.]+)-", readme), [VERSION])
        self.assertEqual(re.findall(r"^git clone --branch v([0-9.]+) ", readme, re.M), [VERSION])
        self.assertIn(f"]({REPO}/releases/tag/v{VERSION})", readme)

    def test_antigravity_inventory(self):
        commands = {p.stem for p in (ROOT / "commands").glob("xc-*.md")}
        skills = {p.parent.name for p in (ROOT / "antigravity/skills").glob("*/SKILL.md")}
        self.assertEqual(skills, commands | {"semantic-crosscheck"})
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        guide = (ROOT / "docs/antigravity.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(\d+)개 `/xc-\*` 명령 스킬", readme), [str(len(commands))])
        self.assertEqual(set(re.findall(r"버전(?:이)? `([0-9.]+)`", guide)), {VERSION})
        self.assertIn(f"명령 스킬 `xc-*` {len(commands)}개", guide)
        self.assertIn(f"{len(commands)}개 명령(`commands/xc-*.md`)", guide)
        self.assertIn(f"스킬 {len(skills)}개(공용 스킬", guide)
        self.assertIn(f"| 스킬 {len(skills)}개 |", guide)
