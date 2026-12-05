"""The console moved from #/bank/* to #/mandato/*: old addresses still land where they should (mandato tab plan)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "apps" / "web"
# routes.ts is plain logic plus icons: Node strips the types, the imports go, and the icons become empty names
LOAD = """
const fs = require('fs'), {stripTypeScriptTypes} = require('module');
const plain = stripTypeScriptTypes(fs.readFileSync(process.argv[1], 'utf8'));
const code = plain.replace(/^import .*$/gm, '').replace(/^export /gm, '');
const resolve = new Function('House', 'Store', 'User', code + '; return resolve;')();
console.log(JSON.stringify(JSON.parse(process.argv[2]).map(resolve)));
"""
HAS_STRIP = "process.exit(require('module').stripTypeScriptTypes ? 0 : 1)"


@pytest.fixture(scope="module")
def resolve():
    if not shutil.which("node") or subprocess.run(["node", "-e", HAS_STRIP], capture_output=True).returncode:
        pytest.skip("needs Node 22.6 or newer")

    def run(*addresses):
        out = subprocess.run(["node", "-e", LOAD, str(WEB / "src" / "routes.ts"), json.dumps(addresses)],
                             check=True, capture_output=True, text=True)
        return json.loads(out.stdout)

    return run


@pytest.mark.parametrize("old,section,sub,rewritten", [
    ("#/bank/overview", "mandato", "overview", "#/mandato/overview"),
    ("#/bank/policy", "mandato", "policy", "#/mandato/policy"),
    ("#/bank/merchants", "mandato", "merchants", "#/mandato/merchants"),
    ("#/bank/audit", "mandato", "audit", "#/mandato/audit"),
    ("#/dashboard", "mandato", "overview", "#/mandato/overview"),
    ("#/dashboard/rules", "mandato", "policy", "#/mandato/policy"),
    ("#/mandato", "mandato", "overview", "#/mandato/overview"),
    ("#/bank", "customer", "bank-app", "#/customer/bank-app"),  # the old bank app link stays the bank app
    ("#/mandato/audit", "mandato", "audit", None),
])
def test_old_and_new_addresses(resolve, old, section, sub, rewritten):
    assert resolve(old) == [{"section": section, "sub": sub, "redirect": rewritten}]
