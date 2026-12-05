"""The console's wording of a decision never claims money moved, or a yes was given, when it was not."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parent.parent / "apps" / "web" / "src" / "verdict.ts"
LOAD = """
const fs = require('fs'), {stripTypeScriptTypes} = require('module');
const code = stripTypeScriptTypes(fs.readFileSync(process.argv[1], 'utf8')).replace(/^export /gm, '');
const text = new Function(code + '; return verdictText;')();
console.log(JSON.stringify(JSON.parse(process.argv[2]).map((a) => text(...a))));
"""


def say(*cases):
    if not shutil.which("node") or subprocess.run(
            ["node", "-e", "process.exit(require('module').stripTypeScriptTypes ? 0 : 1)"], capture_output=True).returncode:
        pytest.skip("needs Node 22.6 or newer")
    out = subprocess.run(["node", "-e", LOAD, str(SOURCE), json.dumps(cases)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_paid_only_when_money_moved():
    assert say(["AUTO", "CAPTURED"], ["AUTO", "REFUNDED"]) == ["გადაიხადა · Mandato AI"] * 2
    for status in ("DECLINED", "MERCHANT_FAILED", "CANCELLED", "FAILED"):
        assert "გადაიხადა · Mandato" not in say(["AUTO", status])[0], status
    assert say(["AUTO", "DECLINED"]) == ["არ გადაიხადა · ბანკმა უარი თქვა"]


def test_a_yes_is_claimed_only_when_it_was_given():
    assert say(["ASK", "CAPTURED", "customer"], ["ASK", "DECLINED", "user_approval"]) == ["ჰკითხა · დაადასტურა მომხმარებელმა"] * 2
    # the card was refused while the money was being held: nobody had answered anything yet
    assert say(["ASK", "DECLINED", "mandato"], ["ASK", "MERCHANT_FAILED", "bank_policy"]) == [
        "არ გადაიხადა · ბანკმა უარი თქვა", "არ გადაიხადა · მაღაზიამ ვერ მიიღო"]
    assert say(["ASK", "REJECTED"], ["ASK", "AWAITING_APPROVAL"], ["BLOCK", "BLOCKED", "firewall"]) == [
        "ჰკითხა · უარყო მომხმარებელმა", "ჰკითხა · ელოდება პასუხს", "დაბლოკა · Firewall"]
