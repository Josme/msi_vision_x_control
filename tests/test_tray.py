"""状态栏托盘（StatusNotifierItem + D-Bus 菜单）协议测试。"""

from __future__ import annotations

import os
import time

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
except (ImportError, ValueError):  # pragma: no cover - 由环境决定
    pytest.skip("需要 PyGObject/Gio", allow_module_level=True)

from msi_control import i18n  # noqa: E402
from msi_control.ui.tray import (  # noqa: E402
    ITEM_INTERFACE,
    ITEM_OBJECT_PATH,
    MENU_INTERFACE,
    MENU_OBJECT_PATH,
    MENU_OPEN,
    MENU_QUIT,
    TrayIcon,
)


@pytest.fixture
def session_bus():
    try:
        server = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
        flags = (
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
            | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        )
        client = Gio.DBusConnection.new_for_address_sync(
            address, flags, None, None
        )
    except GLib.Error as exc:
        pytest.skip(f"需要会话 D-Bus：{exc.message}")
    if server is None or client is None:
        pytest.skip("需要会话 D-Bus")
    try:
        yield server, client
    finally:
        client.close_sync(None)


def _call(connection, destination, path, interface, method, params=None):
    result: dict = {}

    def done(conn, res):
        try:
            result["value"] = conn.call_finish(res)
        except GLib.Error as exc:
            result["error"] = exc

    connection.call(
        destination,
        path,
        interface,
        method,
        params,
        None,
        Gio.DBusCallFlags.NONE,
        3000,
        None,
        done,
    )
    context = GLib.MainContext.default()
    while not result:
        context.iteration(True)
    if "error" in result:
        raise result["error"]
    return result["value"]


def _drain() -> None:
    context = GLib.MainContext.default()
    for _ in range(50):
        if not context.pending():
            break
        while context.pending():
            context.iteration(False)


def _pump_until(predicate, timeout: float = 2.0) -> None:
    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("等待 D-Bus 回调超时")
        if not context.pending():
            time.sleep(0.002)
        while context.pending():
            context.iteration(False)


def test_tray_properties_and_activate(session_bus):
    server, client = session_bus
    opened: list[bool] = []
    quit_called: list[bool] = []
    tray = TrayIcon(
        lambda: opened.append(True),
        lambda: quit_called.append(True),
        bus=server,
        bus_name=f"org.kde.StatusNotifierItem-test-props-{os.getpid()}",
        watcher_bus_name=f"org.kde.StatusNotifierItemTestNoWatcher{os.getpid()}",
    )
    try:
        destination = server.get_unique_name()
        reply = _call(
            client,
            destination,
            ITEM_OBJECT_PATH,
            "org.freedesktop.DBus.Properties",
            "GetAll",
            GLib.Variant("(s)", (ITEM_INTERFACE,)),
        )
        props = reply.unpack()[0]
        assert props["Id"] == "msi-control"
        assert props["Title"] == "MSI Control"
        assert props["Category"] == "ApplicationStatus"
        assert props["IconName"] == "preferences-desktop-display"
        assert props["Menu"] == MENU_OBJECT_PATH
        assert props["ItemIsMenu"] is False

        _call(
            client,
            destination,
            ITEM_OBJECT_PATH,
            ITEM_INTERFACE,
            "Activate",
            GLib.Variant("(ii)", (0, 0)),
        )
        _drain()
        assert opened == [True]
        assert quit_called == []
    finally:
        tray.close()


def test_tray_menu_layout_and_events(session_bus):
    server, client = session_bus
    i18n.set_language("zh")
    opened: list[bool] = []
    quit_called: list[bool] = []
    tray = TrayIcon(
        lambda: opened.append(True),
        lambda: quit_called.append(True),
        bus=server,
        bus_name=f"org.kde.StatusNotifierItem-test-menu-{os.getpid()}",
        watcher_bus_name=f"org.kde.StatusNotifierItemTestNoWatcher{os.getpid()}",
    )
    try:
        destination = server.get_unique_name()
        reply = _call(
            client,
            destination,
            MENU_OBJECT_PATH,
            MENU_INTERFACE,
            "GetLayout",
            GLib.Variant("(iias)", (0, -1, [])),
        )
        revision, root = reply.unpack()
        assert revision == 1
        root_id, root_props, children = root
        assert root_id == 0
        assert root_props["children-display"] == "submenu"
        assert [child[0] for child in children] == [MENU_OPEN, MENU_QUIT]
        assert [child[1]["label"] for child in children] == [
            "打开主界面",
            "退出 MSI Control",
        ]

        i18n.set_language("en")
        reply = _call(
            client,
            destination,
            MENU_OBJECT_PATH,
            MENU_INTERFACE,
            "GetLayout",
            GLib.Variant("(iias)", (0, -1, [])),
        )
        _revision, root = reply.unpack()
        assert [child[1]["label"] for child in root[2]] == [
            "Open Main Window",
            "Quit MSI Control",
        ]
        i18n.set_language("zh")

        group = _call(
            client,
            destination,
            MENU_OBJECT_PATH,
            MENU_INTERFACE,
            "GetGroupProperties",
            GLib.Variant("(aias)", ([0, MENU_OPEN, MENU_QUIT], [])),
        ).unpack()[0]
        by_id = dict(group)
        assert by_id[MENU_OPEN]["enabled"] is True
        assert by_id[MENU_QUIT]["visible"] is True

        _call(
            client,
            destination,
            MENU_OBJECT_PATH,
            MENU_INTERFACE,
            "Event",
            GLib.Variant("(isvu)", (MENU_OPEN, "clicked", GLib.Variant("s", ""), 0)),
        )
        _drain()
        assert opened == [True]

        _call(
            client,
            destination,
            MENU_OBJECT_PATH,
            MENU_INTERFACE,
            "Event",
            GLib.Variant("(isvu)", (MENU_QUIT, "clicked", GLib.Variant("s", ""), 0)),
        )
        _drain()
        assert quit_called == [True]
    finally:
        tray.close()
        i18n.set_language("zh")


def test_tray_registers_with_watcher(session_bus):
    server, client = session_bus
    watcher_name = f"org.kde.StatusNotifierItemTestWatcher{os.getpid()}"
    watcher_xml = """
    <node>
      <interface name="org.kde.StatusNotifierWatcher">
        <method name="RegisterStatusNotifierItem">
          <arg name="service" type="s" direction="in"/>
        </method>
      </interface>
    </node>
    """
    registered: list[str] = []

    def on_call(_conn, _sender, _path, _iface, method, params, invocation):
        if method == "RegisterStatusNotifierItem":
            registered.append(params.unpack()[0])
            invocation.return_value(None)
        else:
            invocation.return_dbus_error(
                "org.freedesktop.DBus.Error.UnknownMethod", method
            )

    iface = Gio.DBusNodeInfo.new_for_xml(watcher_xml).lookup_interface(
        "org.kde.StatusNotifierWatcher"
    )
    client.register_object(
        "/StatusNotifierWatcher", iface, on_call, None, None
    )
    reply = client.call_sync(
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "RequestName",
        GLib.Variant("(su)", (watcher_name, 0)),
        None,
        Gio.DBusCallFlags.NONE,
        3000,
        None,
    )
    assert reply.unpack()[0] == 1

    ready: list[bool] = []
    lost: list[bool] = []
    tray = TrayIcon(
        lambda: None,
        lambda: None,
        bus=server,
        bus_name=f"org.kde.StatusNotifierItem-test-watcher-{os.getpid()}",
        on_registered=lambda: ready.append(True),
        on_unregistered=lambda: lost.append(True),
        watcher_bus_name=watcher_name,
    )
    try:
        _pump_until(lambda: bool(registered) and tray.registered and bool(ready))
        assert registered == [ITEM_OBJECT_PATH]
        assert ready == [True]

        client.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "ReleaseName",
            GLib.Variant("(s)", (watcher_name,)),
            None,
            Gio.DBusCallFlags.NONE,
            3000,
            None,
        )
        _pump_until(lambda: bool(lost) and not tray.registered)
        assert lost == [True]
    finally:
        tray.close()


def test_parse_args_tray_flag():
    if "4.0" not in gi.Repository.get_default().enumerate_versions("Gtk"):
        pytest.skip("需要 GTK4")
    from msi_control.ui.app import parse_args

    assert parse_args([]).tray is False
    assert parse_args(["--tray"]).tray is True
