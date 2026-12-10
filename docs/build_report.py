"""Turn docs/report.html into docs/Design_Document.pdf using Microsoft Edge or Chrome.

Run from the project folder:   python docs/build_report.py
(Edit team names in docs/report.html first.)
"""

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "report.html"
TARGET = HERE / "Design_Document.pdf"

CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "msedge", "google-chrome", "chromium", "chrome",
]


def find_browser():
    for candidate in CANDIDATES:
        path = candidate if Path(candidate).exists() else shutil.which(candidate)
        if path:
            return path
    sys.exit("Could not find Edge or Chrome. Open docs/report.html in a browser and use Print -> Save as PDF.")


def main():
    browser = find_browser()
    subprocess.run(
        [browser, "--headless", "--disable-gpu", "--no-pdf-header-footer",
         f"--print-to-pdf={TARGET}", SOURCE.as_uri()],
        check=True, capture_output=True,
    )
    print(f"Saved {TARGET}")


if __name__ == "__main__":
    main()
