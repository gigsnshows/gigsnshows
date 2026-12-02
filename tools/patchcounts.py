"""
One-off: teach the wallet server's visit counter (~/wallet-server/counts.py) to keep ticket-button clicks.

The site sends {"e": "ticket:<seller>"} when someone taps a ticket button, but the counter only kept the login events
and dropped these. After this, the daily totals have a "ticket" kind (bookmyshow 12, district 7, ...), and
`python3 counts.py` prints them. Run on the server: python3 ~/gigsnshows/tools/patchcounts.py
then restart the service: sudo systemctl restart wallet
Keeps a copy of the original as counts.py.orig. Running it twice changes nothing.
"""
import re
import shutil
import sys
from pathlib import Path

path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "wallet-server" / "counts.py"
src = path.read_text()
if "TICKET =" in src:
    print("already patched:", path)
    sys.exit(0)

out = src
# the rule for a seller's name, next to the rule for error names
out, n1 = re.subn(r"^(ERROR = re\.compile\(.*\)\n)", r'\1TICKET = re.compile(r"^[a-z0-9-]{1,30}$")  # a ticket seller, as the page names it\n', out, count=1, flags=re.M)
# keep "ticket:<seller>" events as kind "ticket"
out, n2 = re.subn(r"^(\s*)elif event in EVENTS:\n(\s*)adds\.append\(\(\"ev\", event\)\)\n",
                  lambda m: (f"{m.group(1)}elif isinstance(event, str) and event.startswith(\"ticket:\") and TICKET.match(event[7:]):\n"
                             f"{m.group(2)}adds.append((\"ticket\", event[7:]))\n" + m.group(0)),
                  out, count=1, flags=re.M)
# and print them
out, n3 = re.subn(r'for kind in \("ref", "device", "city", "ev"\):', 'for kind in ("ref", "device", "city", "ev", "ticket"):', out, count=1)

if not (n1 and n2 and n3):
    print(f"counts.py doesn't look as expected (rule {n1}, event {n2}, report {n3}); nothing changed")
    sys.exit(1)
compile(out, str(path), "exec")  # refuse to write anything that isn't valid Python
shutil.copy2(path, path.with_suffix(".py.orig"))
path.write_text(out)
print("patched:", path, "(original kept as counts.py.orig). Now: sudo systemctl restart wallet")
