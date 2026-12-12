"""逐个运行 tests/ 下的测试脚本，任何一个失败就返回非零。

这些脚本以前没有被任何 CI 步骤执行。依赖 Windows API（pywin32、ctypes.WinDLL）的脚本在非 Windows 上
明确列为 SKIP 并打印原因，不算通过；它们需要在 Windows runner 上跑。
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TIMEOUT = 60
# 在 Linux 上导入即失败：win32crypt、ctypes.WinDLL 或 dragout.kernel32。
WINDOWS_ONLY = {
    "test_bafen_transfer.py", "test_cross_platform_package.py", "test_dragout.py", "test_drive_removal.py",
    "test_task_stall.py", "test_v017_marks.py",
    "test_ui_v008.py", "test_ui_v009.py", "test_ui_v010.py", "test_ui_v012.py", "test_ui_v013.py",
    "test_ui_v014.py", "test_ui_v019.py", "test_ui_v020.py", "test_ui_v021.py", "test_ui_v024.py",
    "test_ui_v025.py", "test_ui_v026.py", "test_ui_v027.py", "test_ui_v028.py",
}


def main() -> int:
    failed, passed, skipped = [], [], []
    for script in sorted(HERE.glob("test_*.py")):
        if script.name in WINDOWS_ONLY and sys.platform != "win32":
            skipped.append(script.name)
            print(f"SKIP {script.name}：依赖 Windows API，需在 Windows 上运行", flush=True)
            continue
        print(f"RUN  {script.name}", flush=True)
        try:
            # 这些脚本出错时 Tk 主循环可能不退出，超时也算失败，继续跑后面的脚本。
            result = subprocess.run([sys.executable, str(script)], cwd=HERE.parent, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            failed.append(script.name)
            print(f"FAIL {script.name}：{TIMEOUT} 秒内没有结束（多半是断言失败后窗口没关）", flush=True)
            continue
        if result.returncode == 0:
            passed.append(script.name)
            print(f"PASS {script.name}", flush=True)
        else:
            failed.append(script.name)
            print(f"FAIL {script.name}\n{result.stdout}{result.stderr}", flush=True)
    print(f"{len(passed)} passed, {len(failed)} failed, {len(skipped)} skipped (Windows only)", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    # Windows runner 的控制台可能是 cp1252，中文输出会抛 UnicodeEncodeError。
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
