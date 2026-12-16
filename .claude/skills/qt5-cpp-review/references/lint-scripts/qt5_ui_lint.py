#!/usr/bin/env python3
"""Deterministic Qt 5.15 C++ & QSS linter for openpilot / ExoPilot UI.

Zero external dependencies (Python 3.8+ stdlib only). Checks mechanically
detectable Qt5 QSS errors, embedded automotive HMI hazards, 20 Hz UI thread
blocking calls, and Qt5 C++ footguns.

Usage:
  python3 qt5_ui_lint.py <file-or-dir>... [--strict]
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

EXTS = {".cc", ".cpp", ".h", ".hpp", ".qss"}


@dataclass(frozen=True)
class Finding:
  path: str
  line: int
  rule: str
  severity: str  # ERROR, WARN
  message: str


WEB_CSS_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
  ("QSS-001", re.compile(r"\bdisplay\s*:\s*(?:flex|grid|inline-flex)\b"), "Web CSS 'display: flex/grid' is ignored by Qt 5.15 QSS; use QLayout."),
  ("QSS-002", re.compile(r"\bbox-shadow\s*:"), "Web CSS 'box-shadow' is ignored by Qt 5.15 QSS; use tonal surface + 1px border."),
  ("QSS-003", re.compile(r"\b(?:@keyframes|animation(?:-name|-duration)?\s*:|transition\s*:)"), "CSS animations/transitions are ignored by Qt 5.15 QSS; use QPropertyAnimation or QPainter."),
  ("QSS-004", re.compile(r"(?<![-\w])transform\s*:"), "Web CSS 'transform' is ignored by Qt 5.15 QSS."),
  ("QSS-005", re.compile(r"\bposition\s*:\s*(?:absolute|fixed|relative)\b"), "Web CSS 'position' is ignored by Qt 5.15 QSS; use QLayout or resizeEvent/setGeometry."),
  ("QSS-006", re.compile(r"(?<![-\w])gap\s*:\s*\d"), "Web CSS 'gap' is ignored by Qt 5.15 QSS; use QLayout::setSpacing()."),
  ("QSS-007", re.compile(r"\bbox-sizing\s*:"), "Web CSS 'box-sizing' is ignored by Qt 5.15 QSS."),
  ("QSS-008", re.compile(r"\bline-height\s*:\s*\d"), "QSS 'line-height' is ignored on Qt5 QLabel widgets; use layout spacing or rich text."),
  ("QSS-009", re.compile(r"^\s*@import\s+url\("), "Qt5 QSS ignores '@import'; compose sheets explicitly in theme::styleSheet()."),
  ("QSS-011", re.compile(r"\btext-transform\s*:"), "Web CSS 'text-transform' is ignored by Qt 5.15 QSS; use QString::toUpper() in C++."),
]

CPP_LINE_PATTERNS: list[tuple[str, str, re.Pattern[str], str]] = [
  ("HMI-001", "WARN", re.compile(r"\bsetSamples\s*\(\s*16\s*\)"), "setSamples(16) fails on Mali-G52/G610 (drops to 0); use setSamples(4) on Rockchip branches."),
  ("HMI-002", "WARN", re.compile(r"\bQGraphics(?:DropShadow|Blur)Effect\b"), "Avoid QGraphicsDropShadowEffect/BlurEffect on embedded GPUs; use flat border elevation."),
  ("HMI-003", "WARN", re.compile(r'QString::fromUtf8\s*\(\s*"\u3000"\s*\)'), "Do not fake indentation with full-width U+3000 space; use layout margins or section headers."),
  ("HMI-004", "WARN", re.compile(r"\bopenSettings\s*\(\s*[1-9]\d*\s*,"), "Hardcoded non-zero panel index in openSettings(); prefer index 0 + panel/param name lookup."),
  ("QT5-001", "ERROR", re.compile(r"\bQ_ASSERT\s*\([^)]*(?:\+\+|--|\bput(?:Bool)?\s*\(|\bremove\s*\(|\berase\s*\(|\bpush_back\s*\()"), "Side effect inside Q_ASSERT() is stripped in release builds."),
  ("QT5-002", "WARN", re.compile(r"\bQt::DirectConnection\b"), "Verify Qt::DirectConnection is strictly same-thread; cross-thread QWidget mutation crashes."),
  ("RT-002", "WARN", re.compile(r"(?<!safe_)\bstd::sto[idf]\s*\("), "Bare std::stoi/stof/stod throws on empty or corrupt Param strings; guard or catch."),
]


def strip_cpp_comment(line: str) -> str:
  idx = line.find("//")
  if idx != -1 and "://" not in line[:idx + 3]:
    return line[:idx]
  return line


def lint_qss_file(path: Path) -> list[Finding]:
  findings: list[Finding] = []
  text = path.read_text(encoding="utf-8", errors="replace")
  in_block_comment = False
  for lineno, raw in enumerate(text.splitlines(), 1):
    line = raw
    if in_block_comment:
      end = line.find("*/")
      if end == -1:
        continue
      line = line[end + 2:]
      in_block_comment = False
    while "/*" in line:
      start = line.find("/*")
      end = line.find("*/", start + 2)
      if end == -1:
        line = line[:start]
        in_block_comment = True
        break
      line = line[:start] + line[end + 2:]
    for rule, pat, msg in WEB_CSS_PATTERNS:
      if pat.search(line):
        findings.append(Finding(str(path), lineno, rule, "ERROR", msg))
  return findings


def lint_cpp_file(path: Path) -> list[Finding]:
  findings: list[Finding] = []
  text = path.read_text(encoding="utf-8", errors="replace")
  lines = text.splitlines()

  # Line-level Qt5/HMI checks + inline QSS checks
  in_qss_raw = False
  in_func: str | None = None
  brace_depth = 0
  func_start_depth = 0

  func_header_re = re.compile(
    r"\b(?:updateState|paintEvent|enterEvent|leaveEvent)\s*\([^)]*\)\s*(?:const\s*)?(?:override\s*)?\{"
  )
  params_read_re = re.compile(r"\b(?:Params\s*\(\s*\)|params_?)\s*\.\s*get(?:Bool)?\s*\(")

  for lineno, raw in enumerate(lines, 1):
    code = strip_cpp_comment(raw)

    # Track inline QSS raw string literals R"(...)"
    if "setStyleSheet" in code and 'R"(' in code:
      in_qss_raw = True
    if in_qss_raw or "setStyleSheet" in code:
      for rule, pat, msg in WEB_CSS_PATTERNS:
        if pat.search(code):
          findings.append(Finding(str(path), lineno, rule, "ERROR", msg))
    if in_qss_raw and ')"' in code:
      in_qss_raw = False

    # Line-level C++ patterns
    for rule, sev, pat, msg in CPP_LINE_PATTERNS:
      if pat.search(code):
        findings.append(Finding(str(path), lineno, rule, sev, msg))

    # Track hot-path & hover functions by brace depth
    m = func_header_re.search(code)
    if m and in_func is None:
      if "updateState" in m.group(0):
        in_func = "updateState"
      elif "paintEvent" in m.group(0):
        in_func = "paintEvent"
      elif "enterEvent" in m.group(0) or "leaveEvent" in m.group(0):
        in_func = "hoverEvent"
      func_start_depth = brace_depth

    if in_func == "updateState" or in_func == "paintEvent":
      if params_read_re.search(code):
        findings.append(
          Finding(
            str(path),
            lineno,
            "RT-001",
            "ERROR",
            f"Synchronous Params read inside {in_func}() (20 Hz hot path); cache with ParamWatcher.",
          )
        )
    elif in_func == "hoverEvent":
      if "setStyleSheet" in code:
        findings.append(
          Finding(
            str(path),
            lineno,
            "HMI-005",
            "WARN",
            "setStyleSheet() inside enterEvent/leaveEvent causes hover churn on touchscreens; use :pressed QSS.",
          )
        )

    brace_depth += code.count("{") - code.count("}")
    if in_func is not None and brace_depth <= func_start_depth:
      in_func = None

  # File-level check: OverlayCameraWidget created without WA_TransparentForMouseEvents
  if "new OverlayCameraWidget" in text and "WA_TransparentForMouseEvents" not in text:
    findings.append(
      Finding(
        str(path),
        1,
        "HMI-006",
        "ERROR",
        "OverlayCameraWidget instantiated without Qt::WA_TransparentForMouseEvents (blocks clicks underneath).",
      )
    )

  # File-level check: app-wide QWidget background rule in main/window/theme
  if path.name in {"main.cc", "window.cc"} and re.search(r"QWidget\s*\{\s*background-color\s*:", text):
    findings.append(
      Finding(
        str(path),
        1,
        "QSS-010",
        "ERROR",
        "Global 'QWidget { background-color: ... }' paints boxes behind transparent QLabels; scope by class/objectName.",
      )
    )

  return findings


def collect_files(targets: list[str]) -> list[Path]:
  files: list[Path] = []
  for target in targets:
    p = Path(target)
    if p.is_file() and p.suffix in EXTS:
      files.append(p)
    elif p.is_dir():
      for child in sorted(p.rglob("*")):
        if child.is_file() and child.suffix in EXTS:
          files.append(child)
  return files


def main(argv: list[str] | None = None) -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("targets", nargs="+", help="Files or directories to lint (.cc, .h, .qss)")
  parser.add_argument("--strict", action="store_true", help="Exit non-zero on warnings as well as errors")
  args = parser.parse_args(argv)

  files = collect_files(args.targets)
  if not files:
    print("No Qt5 C++/QSS files matched.")
    return 0

  all_findings: list[Finding] = []
  for f in files:
    if f.suffix == ".qss":
      all_findings.extend(lint_qss_file(f))
    else:
      all_findings.extend(lint_cpp_file(f))

  errors = [x for x in all_findings if x.severity == "ERROR"]
  warns = [x for x in all_findings if x.severity == "WARN"]

  for item in all_findings:
    print(f"{item.path}:{item.line}: [{item.severity}] {item.rule}: {item.message}")

  print(f"\nScanned {len(files)} file(s): {len(errors)} error(s), {len(warns)} warning(s).")
  if errors or (args.strict and warns):
    return 1
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
