# -*- coding: utf-8 -*-
"""v0.0.28 UI 测试：刻录页免滚动完整显示 + 整页拖入 + 拖拽导出接线。"""
import os
import sys
import tkinter as tk

sys.path.insert(0, os.path.abspath("optical_desk"))
import main as main_mod  # noqa: E402
from main import YaoKeApp, DND_FILES  # noqa: E402
from disc_browser import DiscBrowser  # noqa: E402

results = {}


def check():
    try:
        app.show_tab("burn")
        app.root.update()
        app.root.update_idletasks()
        burn_scroll = app._scrolls[id(app.pages["burn"])]

        # 1) 默认窗口高度下刻录页完整可见，无需滚动
        results["fits_without_scroll"] = (
            burn_scroll.inner.winfo_reqheight() <= burn_scroll.canvas.winfo_height() + 2
            and not burn_scroll.scrollbar_visible
        )

        # 2) 专属拖放区已移除，列表卡片提供整页拖入高亮
        results["drop_zone_removed"] = getattr(app, "drop_zone", None) is None
        results["hint_mentions_drag"] = "拖到本页任意位置" in app.tree_hint.cget("text")
        app._on_page_drag_enter()
        highlighted = app.list_card.cget("highlightbackground") == main_mod.ACCENT
        app._on_page_drag_leave()
        restored = app.list_card.cget("highlightbackground") == main_mod.BORDER
        results["page_drag_highlight"] = highlighted and restored

        # 3) 刻录页整页注册了拖入（tkdnd 无法查询，检查绑定的处理脚本）
        if DND_FILES:
            shell = app.pages["burn"]
            results["burn_page_drop_registered"] = (
                "<<Drop>>" in shell.bind() or bool(shell.bind("<<Drop>>"))
            ) and bool(shell.bind("<<DragEnter>>"))
        else:
            results["burn_page_drop_registered"] = True

        # 4) 刻录页所有操作按钮都在窗口可视范围内
        ry = app.root.winfo_rooty() + app.root.winfo_height()
        bottom_ok = True

        def walk(widget):
            nonlocal bottom_ok
            for child in widget.winfo_children():
                try:
                    if child.winfo_rooty() + child.winfo_height() > ry + 2:
                        bottom_ok = False
                except tk.TclError:
                    continue
                walk(child)

        walk(app.pages["burn"])
        results["burn_buttons_all_visible"] = bottom_ok
        footer_bottom = app.burn_button.winfo_rooty() + app.burn_button.winfo_height()
        results["burn_button_visible"] = footer_bottom <= ry + 2

        # 5) 光盘浏览器：拖出事件已接线，多选取路径正确
        DiscBrowser.load = lambda self: None  # 阻止构造时发起的真实光盘读取
        browser = DiscBrowser(app, "TESTDRIVE", app.pages["disc"])
        from optical.models import FileEntry
        from pathlib import Path
        browser.all_entries = [
            FileEntry("文件A.txt", Path("D:/disc/文件A.txt"), False, 10, 0),
            FileEntry("文件B.txt", Path("D:/disc/文件B.txt"), False, 20, 0),
            FileEntry("目录C", Path("D:/disc/目录C"), True, 0, 0),
        ]
        browser.apply_filter()
        results["browser_entries_listed"] = len(browser.tree.get_children()) == 3
        browser.tree.selection_set(("0", "2"))
        paths = browser._selected_paths()
        results["browser_multi_select_paths"] = len(paths) == 2
        browser.tree.selection_set("1")
        results["browser_single_select_paths"] = len(browser._selected_paths()) == 1
        browser._dragout_start(type("E", (), {"x": 0, "y": 0})())
        moved = type("E", (), {"x": 40, "y": 40})()
        called = {}

        def fake_drag(paths):
            called["paths"] = paths
            return True

        import disc_browser
        original = disc_browser.drag_files_out
        disc_browser.drag_files_out = fake_drag
        try:
            browser._dragout_motion(moved)
        finally:
            disc_browser.drag_files_out = original
        results["browser_dragout_invoked"] = called.get("paths") and len(called["paths"]) == 1
        browser.destroy()

        # 6) dragout 模块可导入且 HDROP 构造正确（真实 COM 对象测试见 smoke_dragout.py）
        from dragout import build_hdrop_bytes, _parse_hdrop_bytes
        blob = build_hdrop_bytes([os.path.abspath(__file__)])
        results["hdrop_roundtrip"] = _parse_hdrop_bytes(blob) == [os.path.abspath(__file__)]
    except Exception as exc:  # noqa: BLE001
        results["exception"] = repr(exc)
    app.force_close()


app = YaoKeApp()
app.root.after(2500, check)
app.run()

failed = [k for k, v in results.items() if v is not True]
print("RESULTS", results)
sys.exit(1 if failed else 0)
