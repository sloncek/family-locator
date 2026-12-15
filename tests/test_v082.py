"""0.8.2: the holiday look is on from December 1 to 26, every year, and off the rest of the year."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

CARD = Path(__file__).parents[1] / "custom_components/family_locator/frontend/family-locator.js"


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_holiday_season_dates():
    src = CARD.read_text()
    fn = re.search(r"const HOLIDAY_SEASON = .*?;\n", src).group(0)
    js = fn + """
const t = (y, m, d) => HOLIDAY_SEASON(new Date(y, m - 1, d, 12));
console.log(JSON.stringify([t(2026,11,30), t(2026,12,1), t(2026,12,15), t(2026,12,26), t(2026,12,27), t(2027,1,1), t(2027,12,1), t(2027,7,4)]));
"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "[false,true,true,true,false,false,true,false]"
