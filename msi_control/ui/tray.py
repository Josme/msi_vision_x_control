"""状态栏托盘图标（StatusNotifierItem + D-Bus 菜单）。

GTK4 不再提供 ``GtkStatusIcon``，这里直接通过 GDBus 实现 freedesktop/KDE 的
StatusNotifierItem 协议，Ubuntu GNOME 自带的 AppIndicator 扩展会在顶栏显示图标：

* 左键点击图标 / 菜单「打开主界面」→ ``on_open``（打开主窗口）
* 右键菜单「退出 MSI Control」→ ``on_quit``（退出程序）

没有托盘服务时不会抛异常中断启动：``registered`` 为 False，由调用方兜底。
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from .. import APP_NAME  # noqa: E402
from ..i18n import t  # noqa: E402

log = logging.getLogger(__name__)

WATCHER_BUS_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_OBJECT_PATH = "/StatusNotifierWatcher"
ITEM_OBJECT_PATH = "/StatusNotifierItem"
MENU_OBJECT_PATH = "/MenuBar"
ITEM_INTERFACE = "org.kde.StatusNotifierItem"
MENU_INTERFACE = "com.canonical.dbusmenu"
ICON_NAME = "preferences-desktop-display"

MENU_OPEN = 1
MENU_QUIT = 2

_ITEM_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="OverlayIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionMovieName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <method name="ContextMenu">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="XAyatanaSecondaryActivate">
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="Scroll">
      <arg name="delta" type="i" direction="in"/>
      <arg name="orientation" type="s" direction="in"/>
    </method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewStatus">
      <arg name="status" type="s"/>
    </signal>
  </interface>
</node>
"""

_MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
  </interface>
</node>
"""


class TrayIcon:
    """在会话总线上注册一个 StatusNotifierItem 托盘图标。"""

    def __init__(
        self,
        on_open: Callable[[], None],
        on_quit: Callable[[], None],
        *,
        bus: Gio.DBusConnection | None = None,
        bus_name: str | None = None,
        on_registered: Callable[[], None] | None = None,
        on_unregistered: Callable[[], None] | None = None,
        watcher_bus_name: str | None = None,
    ):
        self._on_open = on_open
        self._on_quit = on_quit
        self._on_registered = on_registered
        self._on_unregistered = on_unregistered
        self._watcher_bus_name = watcher_bus_name or WATCHER_BUS_NAME
        self._closed = False
        self._registered = False
        self._menu_revision = 1
        self._watcher_sub = 0
        self._own_id = 0
        self._registrations: list[int] = []
        self._cancellable = Gio.Cancellable()

        self._bus = bus or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        if self._bus is None:
            raise RuntimeError("no session bus")
        self._bus_name = bus_name or f"org.kde.StatusNotifierItem-{os.getpid()}-1"

        item_iface = Gio.DBusNodeInfo.new_for_xml(_ITEM_XML).lookup_interface(
            ITEM_INTERFACE
        )
        menu_iface = Gio.DBusNodeInfo.new_for_xml(_MENU_XML).lookup_interface(
            MENU_INTERFACE
        )
        self._registrations.append(
            self._bus.register_object(
                ITEM_OBJECT_PATH,
                item_iface,
                self._on_item_call,
                self._get_item_property,
                None,
            )
        )
        self._registrations.append(
            self._bus.register_object(
                MENU_OBJECT_PATH,
                menu_iface,
                self._on_menu_call,
                self._get_menu_property,
                None,
            )
        )
        self._own_id = Gio.bus_own_name_on_connection(
            self._bus,
            self._bus_name,
            Gio.BusNameOwnerFlags.NONE,
            None,
            None,
        )
        self._watcher_sub = self._bus.signal_subscribe(
            "org.freedesktop.DBus",
            "org.freedesktop.DBus",
            "NameOwnerChanged",
            "/org/freedesktop/DBus",
            self._watcher_bus_name,
            Gio.DBusSignalFlags.NONE,
            self._on_watcher_changed,
        )
        self._register_with_watcher()

    # ------------------------------------------------------------ 属性
    @property
    def registered(self) -> bool:
        """托盘服务是否已接受本图标（没有 AppIndicator 时为 False）。"""
        return self._registered and not self._closed

    def _item_properties(self) -> dict[str, GLib.Variant]:
        return {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "msi-control"),
            "Title": GLib.Variant("s", APP_NAME),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("i", 0),
            "IconThemePath": GLib.Variant("s", ""),
            "Menu": GLib.Variant("o", MENU_OBJECT_PATH),
            "ItemIsMenu": GLib.Variant("b", False),
            "IconName": GLib.Variant("s", ICON_NAME),
            "IconPixmap": GLib.Variant("a(iiay)", []),
            "OverlayIconName": GLib.Variant("s", ""),
            "OverlayIconPixmap": GLib.Variant("a(iiay)", []),
            "AttentionIconName": GLib.Variant("s", ""),
            "AttentionIconPixmap": GLib.Variant("a(iiay)", []),
            "AttentionMovieName": GLib.Variant("s", ""),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", ("", [], APP_NAME, "")),
        }

    def _get_item_property(self, _conn, _sender, _path, _iface, name):
        return self._item_properties().get(name)

    def _get_menu_property(self, _conn, _sender, _path, _iface, name):
        return {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", []),
        }.get(name)

    # ------------------------------------------------------------ 托盘方法
    def _on_item_call(
        self, _conn, _sender, _path, _iface, method, _params, invocation
    ) -> None:
        if method in ("Activate", "SecondaryActivate", "XAyatanaSecondaryActivate"):
            invocation.return_value(None)
            self._invoke(self._on_open)
        elif method in ("ContextMenu", "Scroll"):
            invocation.return_value(None)
        else:
            invocation.return_dbus_error(
                "org.freedesktop.DBus.Error.UnknownMethod", method
            )

    # ------------------------------------------------------------ 菜单
    def _menu_items(self) -> dict[int, tuple[dict[str, GLib.Variant], list[int]]]:
        def item(label_text: str) -> tuple[dict[str, GLib.Variant], list[int]]:
            return (
                {
                    "label": GLib.Variant("s", label_text),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                    "type": GLib.Variant("s", "standard"),
                },
                [],
            )

        return {
            0: (
                {
                    "children-display": GLib.Variant("s", "submenu"),
                    "type": GLib.Variant("s", "standard"),
                },
                [MENU_OPEN, MENU_QUIT],
            ),
            MENU_OPEN: item(t("打开主界面")),
            MENU_QUIT: item(t("退出 MSI Control")),
        }

    @classmethod
    def _build_layout(
        cls,
        items: dict[int, tuple[dict[str, GLib.Variant], list[int]]],
        item_id: int,
        depth: int,
    ) -> tuple[int, dict[str, GLib.Variant], list[GLib.Variant]]:
        props, child_ids = items[item_id]
        children: list[GLib.Variant] = []
        if depth != 0:
            child_depth = depth - 1 if depth > 0 else -1
            for child_id in child_ids:
                child = cls._build_layout(items, child_id, child_depth)
                children.append(GLib.Variant("(ia{sv}av)", child))
        return item_id, props, children

    def _on_menu_call(
        self, _conn, _sender, _path, _iface, method, params, invocation
    ) -> None:
        items = self._menu_items()
        if method == "GetLayout":
            parent_id, depth, _names = params.unpack()
            if parent_id not in items:
                invocation.return_dbus_error(
                    "org.freedesktop.DBus.Error.InvalidArgs", "unknown menu id"
                )
                return
            layout = self._build_layout(items, parent_id, depth)
            invocation.return_value(
                GLib.Variant("(u(ia{sv}av))", (self._menu_revision, layout))
            )
        elif method == "GetGroupProperties":
            ids, _names = params.unpack()
            entries = [(item_id, items[item_id][0]) for item_id in ids if item_id in items]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (entries,)))
        elif method == "GetProperty":
            item_id, name = params.unpack()
            props = items.get(item_id, ({}, []))[0]
            value = props.get(name)
            if value is None:
                invocation.return_dbus_error(
                    "org.freedesktop.DBus.Error.InvalidArgs", name
                )
            else:
                invocation.return_value(GLib.Variant("(v)", (value,)))
        elif method == "Event":
            item_id, event_id, _data, _timestamp = params.unpack()
            invocation.return_value(None)
            self._handle_menu_event(item_id, event_id)
        elif method == "EventGroup":
            (events,) = params.unpack()
            invocation.return_value(GLib.Variant("(ai)", ([],)))
            for item_id, event_id, _data, _timestamp in events:
                self._handle_menu_event(item_id, event_id)
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_dbus_error(
                "org.freedesktop.DBus.Error.UnknownMethod", method
            )

    def _handle_menu_event(self, item_id: int, event_id: str) -> None:
        if event_id != "clicked":
            return
        if item_id == MENU_OPEN:
            self._invoke(self._on_open)
        elif item_id == MENU_QUIT:
            self._invoke(self._on_quit)

    # ------------------------------------------------------------ 注册/生命周期
    def _register_with_watcher(self) -> None:
        if self._closed or self._cancellable.is_cancelled():
            return
        try:
            self._bus.call(
                self._watcher_bus_name,
                WATCHER_OBJECT_PATH,
                WATCHER_BUS_NAME,
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (ITEM_OBJECT_PATH,)),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                self._cancellable,
                self._on_register_reply,
            )
        except GLib.Error as exc:
            log.debug("状态栏托盘服务不可用：%s", exc.message)

    def _on_register_reply(self, connection, result) -> None:
        try:
            connection.call_finish(result)
        except GLib.Error as exc:
            log.debug("状态栏托盘服务不可用：%s", exc.message)
            self._registered = False
            return
        was_registered = self._registered
        self._registered = True
        if not was_registered and self._on_registered is not None:
            try:
                self._on_registered()
            except Exception:  # 回调异常不应破坏 D-Bus 主循环
                log.exception("状态栏托盘注册回调失败")

    def _on_watcher_changed(
        self, _conn, _sender, _path, _iface, _signal, params, _data=None
    ) -> None:
        _name, _old, new_owner = params.unpack()
        if self._closed:
            return
        if not new_owner:
            if self._registered:
                self._registered = False
                if self._on_unregistered is not None:
                    try:
                        self._on_unregistered()
                    except Exception:
                        log.exception("状态栏托盘注销回调失败")
            return
        self._register_with_watcher()

    def refresh(self) -> None:
        """菜单文本（例如界面语言）变化后通知状态栏刷新。"""
        if self._closed:
            return
        self._menu_revision += 1
        try:
            self._bus.emit_signal(
                None,
                MENU_OBJECT_PATH,
                MENU_INTERFACE,
                "LayoutUpdated",
                GLib.Variant("(ui)", (self._menu_revision, 0)),
            )
        except GLib.Error as exc:
            log.debug("刷新状态栏菜单失败：%s", exc.message)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._registered = False
        self._cancellable.cancel()
        if self._watcher_sub:
            self._bus.signal_unsubscribe(self._watcher_sub)
            self._watcher_sub = 0
        for registration in self._registrations:
            self._bus.unregister_object(registration)
        self._registrations.clear()
        if self._own_id:
            Gio.bus_unown_name(self._own_id)
            self._own_id = 0

    @staticmethod
    def _invoke(callback: Callable[[], None]) -> None:
        def run() -> bool:
            try:
                callback()
            except Exception:  # 托盘回调异常不应破坏 D-Bus 主循环
                log.exception("状态栏托盘回调失败")
            return False

        GLib.idle_add(run)
