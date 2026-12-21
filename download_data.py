"""Download and extract the public challenge dataset next to this script."""

from pathlib import Path
from urllib.request import urlopen
import zipfile


URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797833337810-zippto_night_owl_v1.1.zip"
ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "zippto_night_owl_dataset.zip"
EXPECTED = {
    "orders.csv", "customers.csv", "stores.csv", "riders.csv",
    "experiment_assignment.csv", "cost_rider_by_hour.csv", "cost_sheet.json",
    "questions.md", "README.md",
}

with urlopen(URL, timeout=120) as response:
    ARCHIVE.write_bytes(response.read())

with zipfile.ZipFile(ARCHIVE) as archive:
    for member in archive.namelist():
        name = Path(member).name
        if name in EXPECTED:
            (ROOT / name).write_bytes(archive.read(member))

ARCHIVE.unlink()
print("Dataset extracted beside analyze.py")

