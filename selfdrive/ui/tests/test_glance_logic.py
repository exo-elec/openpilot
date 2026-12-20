"""Pure logic behind the driving-screen glance overlays (selfdrive/ui/qt/onroad/glance_logic.h).

Compiles a small C++ check against the header, so it needs only a C++ compiler: no Qt, cereal or build.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

HEADER = Path(__file__).resolve().parents[1] / "qt" / "onroad" / "glance_logic.h"

CHECK = r'''
#include <cassert>
#include <cmath>
#include "glance_logic.h"

int main() {
  ValueChangeWatch w;
  assert(!w.update(80.f, true));            // the first value only primes: no popup when a drive starts
  assert(!w.update(80.4f, true));           // same whole number
  assert(w.update(90.f, true) && w.last() == 90);
  assert(!w.update(0.f, false));            // cruise off keeps the last value
  assert(!w.update(90.f, true));            // back on at the same speed: nothing
  assert(w.update(100.f, true) && w.last() == 100);
  assert(!w.update(NAN, true));
  w.reset();
  assert(!w.update(50.f, true));            // a new drive primes again

  assert(flashOn(0, 800) && flashOn(399, 800) && !flashOn(400, 800) && !flashOn(799, 800) && flashOn(800, 800));
  assert(flashOn(123, 0));                  // no period: steady on
  return 0;
}
'''


@pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")
def test_glance_logic(tmp_path):
  src = tmp_path / "check.cc"
  src.write_text(CHECK)
  exe = tmp_path / "check"
  subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", f"-I{HEADER.parent}", str(src), "-o", str(exe)], check=True)
  subprocess.run([str(exe)], check=True)
