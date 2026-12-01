# -*- coding: utf-8 -*-
"""拖拽导出测试：不发起真实拖拽，直接调 vtable 验证 COM 对象行为。"""
import ctypes
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "optical_desk"))
from dragout import (  # noqa: E402
    CF_HDROP, DATADIR_GET, DVASPECT_CONTENT, FORMATETC, IID_IDataObject, IID_IDropSource,
    IID_IEnumFORMATETC, IID_IUnknown, S_OK, STGMEDIUM, TYMED_HGLOBAL, _parse_hdrop_bytes,
    build_drag_objects, build_hdrop_bytes, kernel32,
)

failures = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)


# 1) HDROP 字节构造与解析往返
with tempfile.TemporaryDirectory() as tmp:
    f1 = os.path.join(tmp, "资料.txt")
    f2 = os.path.join(tmp, "子目录")
    open(f1, "w").close()
    os.mkdir(f2)
    blob = build_hdrop_bytes([f1, f2])
    parsed = _parse_hdrop_bytes(blob)
    check("hdrop_roundtrip", parsed == [f1, f2])

# 2) 构造 COM 对象
payload = build_hdrop_bytes([os.path.abspath(__file__)])
data_obj, source_obj, keepalive = build_drag_objects(payload)

# 3) 通过 vtable 调 QueryInterface：四个已知接口都应返回自身
vtbl_entries = ctypes.cast(data_obj.lpVtbl, ctypes.POINTER(ctypes.c_uint64))
for target, name in ((IID_IUnknown, "IUnknown"), (IID_IDataObject, "IDataObject"),
                     (IID_IDropSource, "IDropSource")):
    QI = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
        vtbl_entries[0])
    out = ctypes.c_void_p()
    guid_bytes = bytes(target)
    guid_buf = ctypes.create_string_buffer(guid_bytes)
    hr = QI(ctypes.byref(data_obj), ctypes.cast(guid_buf, ctypes.c_void_p), ctypes.byref(out))
    check(f"qi_{name}", hr == S_OK and out.value == ctypes.addressof(data_obj))

# 4) QueryGetData 支持 CF_HDROP/TYMED_HGLOBAL
fe = FORMATETC(CF_HDROP, None, DVASPECT_CONTENT, -1, TYMED_HGLOBAL)
CALL = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)
QueryGetData = CALL(vtbl_entries[5])
hr = QueryGetData(ctypes.byref(data_obj), ctypes.byref(fe))
check("query_get_data_ok", hr == S_OK)
bad_fe = FORMATETC(9999, None, DVASPECT_CONTENT, -1, TYMED_HGLOBAL)
hr = QueryGetData(ctypes.byref(data_obj), ctypes.byref(bad_fe))
check("query_get_data_bad", hr != S_OK)

# 5) GetData 返回的 HGLOBAL 内容与原路径一致
CALL3 = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
GetData = CALL3(vtbl_entries[3])
medium = STGMEDIUM()
hr = GetData(ctypes.byref(data_obj), ctypes.byref(fe), ctypes.byref(medium))
check("get_data_hr", hr == S_OK and medium.tymed == TYMED_HGLOBAL and bool(medium.hGlobal))
if hr == S_OK:
    size = kernel32.GlobalSize(medium.hGlobal)
    locked = kernel32.GlobalLock(medium.hGlobal)
    raw = ctypes.string_at(locked, size)
    kernel32.GlobalUnlock(medium.hGlobal)
    parsed = _parse_hdrop_bytes(raw)
    check("get_data_payload", parsed == [os.path.abspath(__file__)])
    kernel32.GlobalFree(medium.hGlobal)

# 6) EnumFormatEtc → Next 返回 CF_HDROP
EnumFormatEtc = CALL3(vtbl_entries[8])
penum = ctypes.c_void_p()
hr = EnumFormatEtc(ctypes.byref(data_obj), DATADIR_GET, ctypes.byref(penum))
check("enum_format_etc", hr == S_OK and bool(penum))
if hr == S_OK and penum:
    enum_vtbl = ctypes.cast(penum, ctypes.POINTER(ctypes.c_uint64))
    Next = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_ulong,
                              ctypes.c_void_p, ctypes.c_void_p)(enum_vtbl[3])
    got = FORMATETC()
    fetched = ctypes.c_ulong(0)
    hr = Next(penum, 1, ctypes.byref(got), ctypes.byref(fetched))
    check("enum_next", hr == S_OK and fetched.value == 1 and got.cfFormat == CF_HDROP)

print("FAILURES:", failures)
sys.exit(1 if failures else 0)
