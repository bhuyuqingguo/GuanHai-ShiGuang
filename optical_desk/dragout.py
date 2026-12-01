# -*- coding: utf-8 -*-
"""Windows OLE 拖拽导出：把本地文件/文件夹从界面直接拖向资源管理器等放置目标。

tkinterdnd2/tkdnd 只支持“拖入”，拖出必须由本模块实现 IDropSource + IDataObject，
通过 ole32.DoDragDrop 发起系统级拖拽。全部逻辑用 ctypes 实现，任何一步失败都
抛异常，由调用方降级处理，绝不让拖拽导出拖垮主程序。
"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path

CF_HDROP = 15
DVASPECT_CONTENT = 1
TYMED_HGLOBAL = 1
DROPEFFECT_COPY = 1
DRAGDROP_S_DROP = 0x00040100
DRAGDROP_S_CANCEL = 0x00040101
DRAGDROP_S_USEDEFAULTCURSORS = 0x00040102
S_OK = 0
S_FALSE = 1
E_NOTIMPL = 0x80004001
E_NOINTERFACE = 0x80004002
DATA_E_FORMATETC = 0x80040064
OLE_E_ADVISENOTSUPPORTED = 0x80040003
RPC_E_CHANGED_MODE = 0x80010106
VK_ESCAPE = 0x1B
GMEM_MOVEABLE = 0x0002
MK_LBUTTON = 0x0001
DATADIR_GET = 1


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.ULONG), ("Data2", wintypes.USHORT),
                ("Data3", wintypes.USHORT), ("Data4", wintypes.BYTE * 8)]


def _guid(d1, d2, d3, d4) -> _GUID:
    return _GUID(d1, d2, d3, (wintypes.BYTE * 8)(*d4))


IID_IUnknown = _guid(0x00000000, 0x0000, 0x0000, (0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46))
IID_IDataObject = _guid(0x0000010E, 0x0000, 0x0000, (0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46))
IID_IDropSource = _guid(0x00000121, 0x0000, 0x0000, (0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46))
IID_IEnumFORMATETC = _guid(0x00000103, 0x0000, 0x0000, (0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46))


class FORMATETC(ctypes.Structure):
    _fields_ = [("cfFormat", wintypes.USHORT), ("ptd", ctypes.c_void_p),
                ("dwAspect", wintypes.DWORD), ("lindex", wintypes.LONG),
                ("tymed", wintypes.DWORD)]


class STGMEDIUM(ctypes.Structure):
    _fields_ = [("tymed", wintypes.DWORD), ("hGlobal", wintypes.HGLOBAL),
                ("pUnkForRelease", ctypes.c_void_p)]


class DROPFILES(ctypes.Structure):
    _fields_ = [("pFiles", wintypes.DWORD), ("pt", wintypes.POINT),
                ("fNC", wintypes.BOOL), ("fWide", wintypes.BOOL)]


DROPFILES_HEADER_SIZE = ctypes.sizeof(DROPFILES)


def build_hdrop_bytes(paths) -> bytes:
    """构造 DROPFILES 结构的字节内容（宽字符、双空结尾），供单测直接验证。"""
    resolved = []
    for p in paths:
        text = str(Path(p))
        if not os.path.isabs(text):
            text = str(Path(text).resolve())
        resolved.append(text.replace("/", os.sep))
    if not resolved:
        raise ValueError("拖拽导出至少需要一个路径")
    body = "\0".join(resolved).encode("utf-16-le") + b"\0\0"
    header = DROPFILES(DROPFILES_HEADER_SIZE, wintypes.POINT(0, 0), False, True)
    return bytes(header) + body


def _parse_hdrop_bytes(data: bytes) -> list[str]:
    """测试辅助：把 DROPFILES 字节解析回路径列表。"""
    header = DROPFILES.from_buffer_copy(data[:DROPFILES_HEADER_SIZE])
    body = data[header.pFiles:].decode("utf-16-le")
    return [part for part in body.split("\0") if part]


if sys.platform == "win32":
    ole32 = ctypes.windll.ole32
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    ole32.DoDragDrop.restype = ctypes.c_long
    ole32.DoDragDrop.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                 wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]

    _ole_initialized = False

    def _ensure_ole():
        global _ole_initialized
        if _ole_initialized:
            return
        result = ole32.OleInitialize(None)
        if result not in (S_OK, S_FALSE, RPC_E_CHANGED_MODE):
            raise ctypes.WinError(ctypes.get_last_error() or result)
        _ole_initialized = True

    # ---- COM 方法签名（stdcall） ----
    _QI = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID),
                             ctypes.POINTER(ctypes.c_void_p))
    _ADDREF = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    _RELEASE = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    _GETDATA = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(FORMATETC),
                                  ctypes.POINTER(STGMEDIUM))
    _QUERYGETDATA = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(FORMATETC))
    _SETDATA = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(FORMATETC),
                                  ctypes.POINTER(STGMEDIUM), wintypes.BOOL)
    _ENUMFORMATETC = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.POINTER(ctypes.c_void_p))
    _GETCANONICAL = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                       ctypes.POINTER(FORMATETC), ctypes.POINTER(FORMATETC))
    _DADVISE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(FORMATETC),
                                  wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD))
    _DUNADVISE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.DWORD)
    _ENUMDADVISE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
    _QUERYCONTINUE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD)
    _GIVEFEEDBACK = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.DWORD)
    _ENUM_NEXT = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.ULONG,
                                    ctypes.POINTER(FORMATETC), ctypes.POINTER(wintypes.ULONG))
    _ENUM_SKIP = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.ULONG)
    _ENUM_RESET = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
    _ENUM_CLONE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))

    def _same_guid(a: _GUID, b: _GUID) -> bool:
        return (a.Data1, a.Data2, a.Data3, bytes(a.Data4)) == \
               (b.Data1, b.Data2, b.Data3, bytes(b.Data4))

    def _make_hglobal(data: bytes) -> wintypes.HGLOBAL:
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            raise ctypes.WinError()
        locked = kernel32.GlobalLock(handle)
        if not locked:
            kernel32.GlobalFree(handle)
            raise ctypes.WinError()
        try:
            ctypes.memmove(locked, data, len(data))
        finally:
            kernel32.GlobalUnlock(handle)
        return handle

    class _ComObject(ctypes.Structure):
        """通用 COM 对象：首字段为 vtable 指针，紧随自定义状态。"""
        _fields_ = [("lpVtbl", ctypes.c_void_p)]

    def _wrap_callbacks(callbacks) -> tuple:
        """把 python 函数包装成 vtable（callback 对象由调用方保活）。"""
        vtable = (ctypes.c_void_p * len(callbacks))(
            *[ctypes.cast(cb, ctypes.c_void_p) for cb in callbacks])
        obj = _ComObject(ctypes.cast(ctypes.pointer(vtable), ctypes.c_void_p))
        return obj, vtable

    def build_drag_objects(payload: bytes):
        """构造 IDataObject / IDropSource / IEnumFORMATETC 三个 COM 对象。

        返回 (data_obj, source_obj, keepalive)。keepalive 必须一直持有到拖拽结束。
        """
        keepalive: list = []

        def get_data(this, pformatetc, pmedium):
            try:
                if not pformatetc or not _format_supported(pformatetc.contents):
                    return DATA_E_FORMATETC
                pmedium.contents.tymed = TYMED_HGLOBAL
                pmedium.contents.hGlobal = _make_hglobal(payload)  # 所有权移交调用方
                pmedium.contents.pUnkForRelease = None
                return S_OK
            except Exception:
                return DATA_E_FORMATETC

        def get_data_here(this, pformatetc, pmedium):
            return DATA_E_FORMATETC

        def query_get_data(this, pformatetc):
            if pformatetc and _format_supported(pformatetc.contents):
                return S_OK
            return DATA_E_FORMATETC

        def set_data(this, pformatetc, pmedium, release):
            return E_NOTIMPL

        def get_canonical(this, petcin, petcout):
            return DATA_E_FORMATETC

        def dadvise(this, pformatetc, advf, padsink, pdwconnection):
            return OLE_E_ADVISENOTSUPPORTED

        def dunadvise(this, dwconnection):
            return OLE_E_ADVISENOTSUPPORTED

        def enum_dadvise(this, ppenum):
            return OLE_E_ADVISENOTSUPPORTED

        enum_index = {"pos": 0}

        def enum_next(this, celt, rgelt, pcelt_fetched):
            fetched = 0
            if enum_index["pos"] == 0 and celt >= 1:
                rgelt[0] = FORMATETC(CF_HDROP, None, DVASPECT_CONTENT, -1, TYMED_HGLOBAL)
                enum_index["pos"] += 1
                fetched = 1
            if pcelt_fetched:
                pcelt_fetched[0] = fetched
            return S_OK if fetched == celt else S_FALSE

        def enum_skip(this, celt):
            enum_index["pos"] = min(1, enum_index["pos"] + int(celt))
            return S_OK

        def enum_reset(this):
            enum_index["pos"] = 0
            return S_OK

        def enum_clone(this, ppenum):
            if not ppenum:
                return E_NOTIMPL
            ctypes.cast(ppenum, ctypes.POINTER(ctypes.c_void_p))[0] = this
            return S_OK

        def query_continue_drag(this, escape_pressed, grfkeystate):
            if escape_pressed or (user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000):
                return DRAGDROP_S_CANCEL
            if not (grfkeystate & MK_LBUTTON):
                return DRAGDROP_S_DROP
            return S_OK

        def give_feedback(this, effect):
            return DRAGDROP_S_USEDEFAULTCURSORS

        qi_cb = _QI(_query_interface)
        addref_cb = _ADDREF(_addref)
        release_cb = _RELEASE(_release)
        keepalive += [qi_cb, addref_cb, release_cb]

        enum_callbacks = [qi_cb, addref_cb, release_cb,
                          _ENUM_NEXT(enum_next), _ENUM_SKIP(enum_skip),
                          _ENUM_RESET(enum_reset), _ENUM_CLONE(enum_clone)]
        enum_obj, enum_vtable = _wrap_callbacks(enum_callbacks)
        keepalive += [enum_callbacks, enum_vtable, enum_obj]

        def enum_format_etc(this, direction, ppenum):
            if not ppenum or direction != DATADIR_GET:
                return E_NOTIMPL
            ctypes.cast(ppenum, ctypes.POINTER(ctypes.c_void_p))[0] = \
                ctypes.cast(ctypes.byref(enum_obj), ctypes.POINTER(ctypes.c_void_p)).contents
            return S_OK

        data_callbacks = [qi_cb, addref_cb, release_cb,
                          _GETDATA(get_data), _GETDATA(get_data_here),
                          _QUERYGETDATA(query_get_data), _GETCANONICAL(get_canonical),
                          _SETDATA(set_data), _ENUMFORMATETC(enum_format_etc),
                          _DADVISE(dadvise), _DUNADVISE(dunadvise), _ENUMDADVISE(enum_dadvise)]
        data_obj, data_vtable = _wrap_callbacks(data_callbacks)

        source_callbacks = [qi_cb, addref_cb, release_cb,
                            _QUERYCONTINUE(query_continue_drag), _GIVEFEEDBACK(give_feedback)]
        source_obj, source_vtable = _wrap_callbacks(source_callbacks)

        keepalive += [data_callbacks, data_vtable, data_obj,
                      source_callbacks, source_vtable, source_obj]
        return data_obj, source_obj, keepalive

    def _format_supported(fe: FORMATETC) -> bool:
        return (fe.cfFormat == CF_HDROP and fe.dwAspect == DVASPECT_CONTENT
                and fe.lindex == -1 and bool(fe.tymed & TYMED_HGLOBAL))

    def _query_interface(this, riid, ppv):
        """IUnknown.QueryInterface：四个已知接口都返回自身。"""
        if not riid or not ppv:
            return E_NOTIMPL
        wanted = riid.contents
        known = (IID_IUnknown, IID_IDataObject, IID_IDropSource, IID_IEnumFORMATETC)
        if any(_same_guid(wanted, g) for g in known):
            ctypes.cast(ppv, ctypes.POINTER(ctypes.c_void_p))[0] = this
            return S_OK
        ctypes.cast(ppv, ctypes.POINTER(ctypes.c_void_p))[0] = None
        return E_NOINTERFACE

    def _addref(this):
        return 2  # 拖拽期间由 keepalive 保活，引用计数只做摆设

    def _release(this):
        return 1

    def drag_files_out(paths) -> bool:
        """发起系统拖拽，返回用户是否完成了复制放置。"""
        if not paths:
            return False
        _ensure_ole()
        payload = build_hdrop_bytes(paths)
        data_obj, source_obj, keepalive = build_drag_objects(payload)
        try:
            effect = wintypes.DWORD(DROPEFFECT_COPY)
            result = ole32.DoDragDrop(ctypes.cast(ctypes.byref(data_obj), ctypes.c_void_p),
                                      ctypes.cast(ctypes.byref(source_obj), ctypes.c_void_p),
                                      DROPEFFECT_COPY, ctypes.byref(effect))
            # DRAGDROP_S_DROP / DRAGDROP_S_CANCEL 都表示拖拽正常结束
            if result in (DRAGDROP_S_DROP, DRAGDROP_S_CANCEL, S_OK):
                return result == DRAGDROP_S_DROP and bool(effect.value & DROPEFFECT_COPY)
            raise ctypes.WinError(result)
        finally:
            keepalive.clear()

else:
    def drag_files_out(paths) -> bool:
        raise RuntimeError("拖拽导出仅支持 Windows 平台")

    def build_drag_objects(payload: bytes):
        raise RuntimeError("拖拽导出仅支持 Windows 平台")
