"""Simulated routers that speak the real protocols, for test_router_integrations_golden.py.

A stand-in for a *library* agrees with whatever the plugin calls: three bundled plugins called
functions that their library never had, and every test was green. Here the plugin runs with its real
library, and only the router on the other end of the line is simulated.

Every router has the same people at home: a wired NAS, a phone on 5 GHz and a laptop on 2.4 GHz.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import json
import re
import socketserver
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse
from xml.sax.saxutils import escape

PASSWORD = "correct horse"
WAN_IP = "81.2.69.160"             # public: documentation addresses count as private
PROVIDER = "81.2.69.1"
NAS = ("192.168.1.10", "00:11:32:AA:BB:01", "nas")
PHONE = ("192.168.1.20", "3C:22:FB:AA:BB:02", "annas-iphone")
LAPTOP = ("192.168.1.30", "A4:83:E7:AA:BB:03", "laptop")


class _WebRouter:
    """An HTTP server on a free port of this PC. ``handle(request)`` returns (status, headers, body)."""
    silent = False              # True: takes every request and never answers it
    starting = False            # True: just switched on; its web server is there, what is behind it is not

    def __init__(self, certificate: tuple | None = None):
        router = self
        self.refused = 0        # sign-ins with a wrong password
        self._closed = threading.Event()

        class _Request(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _answer(self):
                size = int(self.headers.get("Content-Length") or 0)
                self.body = self.rfile.read(size).decode("utf-8")
                if router.silent:
                    router._closed.wait(60)
                    return
                status, headers, body = ((503, {"Content-Type": "text/html"}, _HTML.format("503 Service Unavailable"))
                                         if router.starting else router.handle(self))
                data = body if isinstance(body, bytes) else body.encode("utf-8")
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _answer

            def log_message(self, *_):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Request)
        self._server.daemon_threads = True
        if certificate:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(*certificate)
            self._server.socket = context.wrap_socket(self._server.socket, server_side=True)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def handle(self, request) -> tuple[int, dict, str]:
        raise NotImplementedError

    def close(self) -> None:
        self._closed.set()
        self._server.shutdown()
        self._server.server_close()


# ── AVM FRITZ!Box: TR-064 (UPnP descriptions and SOAP on port 49000) ──────────

_DEVICE = """<?xml version="1.0"?><root xmlns="{space}"><specVersion><major>1</major><minor>0</minor>
</specVersion>{system}<device><deviceType>urn:{org}:device:InternetGatewayDevice:1</deviceType>
<friendlyName>FRITZ!Box 7590</friendlyName><manufacturer>AVM</manufacturer>
<modelName>FRITZ!Box 7590</modelName><serviceList>{services}</serviceList></device></root>"""
_HTML = "<HTML><HEAD><TITLE>{0}</TITLE></HEAD><BODY><H1>{0}</H1></BODY></HTML>"
_SERVICE = ("<service><serviceType>urn:{org}:service:{name}</serviceType><serviceId>urn:{org}:serviceId:{id}"
            "</serviceId><controlURL>/upnp/control/{id}</controlURL><eventSubURL>/upnp/control/{id}</eventSubURL>"
            "<SCPDURL>/{id}SCPD.xml</SCPDURL></service>")


class FritzBox(_WebRouter):
    user = "fritz3456"          # every box names its own first user; the app is never told
    apps_allowed = True         # False: "Allow access for applications" is off in the box
    _ACTIONS = {
        "LANConfigSecurity1": {
            "X_AVM-DE_GetUserList": {"NewX_AVM-DE_UserList": (
                f'<List><Username last_user="1">{user}</Username></List>', "string")},
        },
        "WANIPConn1": {
            "GetStatusInfo": {"NewConnectionStatus": ("Connected", "string"),
                              "NewLastConnectionError": ("ERROR_NONE", "string"),
                              "NewUptime": ("93784", "ui4")},
            "GetExternalIPAddress": {"NewExternalIPAddress": (WAN_IP, "string")},
        },
        "DeviceInfo1": {"GetInfo": {"NewModelName": ("FRITZ!Box 7590", "string"),
                                    "NewSoftwareVersion": ("154.07.57", "string"),
                                    "NewUpTime": ("864000", "ui4")}},
        "Hosts1": {"GetGenericHostEntry": {}},
    }
    _HOSTS = ((*NAS, "Ethernet", "1"), (*PHONE, "802.11", "1"), (*LAPTOP, "802.11", "1"),
              ("192.168.1.99", "00:00:5E:AA:BB:99", "old-printer", "Ethernet", "0"))
    _HOST_FIELDS = {"NewIPAddress": "string", "NewMACAddress": "string", "NewHostName": "string",
                    "NewInterfaceType": "string", "NewActive": "boolean", "NewAddressSource": "string",
                    "NewLeaseTimeRemaining": "i4"}

    def handle(self, request):
        path = urlparse(request.path).path
        if path == "/tr64desc.xml" and not self.apps_allowed:
            return 404, {"Content-Type": "text/html"}, _HTML.format("404 Not Found (ERR_NOT_FOUND)")
        if path == "/tr64desc.xml":
            services = "".join(_SERVICE.format(org="dslforum-org", name=n, id=i) for n, i in
                               (("DeviceInfo:1", "DeviceInfo1"), ("Hosts:1", "Hosts1"),
                                ("LANConfigSecurity:1", "LANConfigSecurity1")))
            system = ("<systemVersion><HW>226</HW><Major>154</Major><Minor>7</Minor><Patch>57</Patch>"
                      "<Buildnumber>110745</Buildnumber><Display>154.07.57</Display></systemVersion>")
            return 200, {"Content-Type": "text/xml"}, _DEVICE.format(
                space="urn:dslforum-org:device-1-0", org="dslforum-org", system=system, services=services)
        if path == "/igddesc.xml":
            return 200, {"Content-Type": "text/xml"}, _DEVICE.format(
                space="urn:schemas-upnp-org:device-1-0", org="schemas-upnp-org", system="",
                services=_SERVICE.format(org="schemas-upnp-org", name="WANIPConnection:1", id="WANIPConn1"))
        if path.endswith("SCPD.xml"):
            return 200, {"Content-Type": "text/xml"}, self._description(path[1:-len("SCPD.xml")])
        service = path.rsplit("/", 1)[-1]
        if service in ("DeviceInfo1", "Hosts1") and not self._signed_in(request):
            return (401, {"WWW-Authenticate": 'Digest realm="HTTPS Access",nonce="5D0B7D3E",algorithm=MD5,qop="auth"'},
                    _HTML.format("401 Unauthorized (ERR_NONE)"))
        return self._call(service, request)

    def _description(self, service: str) -> str:
        actions, variables = "", ""
        for action, answers in self._ACTIONS[service].items():
            fields = ({k: t for k, (_v, t) in answers.items()} if answers
                      else {"NewIndex": "ui2", **self._HOST_FIELDS})
            arguments = ""
            for field, kind in fields.items():
                way = "in" if field == "NewIndex" else "out"
                arguments += (f"<argument><name>{field}</name><direction>{way}</direction>"
                              f"<relatedStateVariable>{action}{field}</relatedStateVariable></argument>")
                variables += (f'<stateVariable sendEvents="no"><name>{action}{field}</name>'
                              f"<dataType>{kind}</dataType></stateVariable>")
            actions += f"<action><name>{action}</name><argumentList>{arguments}</argumentList></action>"
        return ('<?xml version="1.0"?><scpd xmlns="urn:dslforum-org:service-1-0"><specVersion><major>1</major>'
                f"<minor>0</minor></specVersion><actionList>{actions}</actionList>"
                f"<serviceStateTable>{variables}</serviceStateTable></scpd>")

    def _signed_in(self, request) -> bool:
        given = dict(re.findall(r'(\w+)="?([^",]+)"?', request.headers.get("Authorization", "")))
        if not given:
            return False

        def md5(text: str) -> str:              # what digest sign-in is made of (RFC 7616)
            return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()
        user = md5(f"{self.user}:HTTPS Access:{PASSWORD}")
        call = md5(f"{request.command}:{given['uri']}")
        good = md5(f"{user}:{given['nonce']}:{given['nc']}:{given['cnonce']}:{given['qop']}:{call}")
        self.refused += given["response"] != good
        return given["username"] == self.user and given["response"] == good

    def _call(self, service: str, request):
        kind, action = request.headers["Soapaction"].strip('"').split("#")
        values = {k: v for k, (v, _t) in self._ACTIONS[service][action].items()}
        if action == "GetGenericHostEntry":
            index = int(re.search(r"<NewIndex>(\d+)<", request.body).group(1))
            if index >= len(self._HOSTS):
                return 500, {"Content-Type": "text/xml"}, _envelope(
                    "<s:Fault>\n<faultcode>s:Client</faultcode>\n<faultstring>UPnPError</faultstring>\n<detail>\n"
                    '<UPnPError xmlns="urn:dslforum-org:control-1-0">\n<errorCode>713</errorCode>\n'
                    "<errorDescription>SpecifiedArrayIndexInvalid</errorDescription>\n</UPnPError>\n</detail>\n</s:Fault>")
            ip, mac, name, interface, active = self._HOSTS[index]
            values = {"NewIPAddress": ip, "NewMACAddress": mac, "NewHostName": name, "NewInterfaceType": interface,
                      "NewActive": active, "NewAddressSource": "DHCP", "NewLeaseTimeRemaining": "0"}
        fields = "".join(f"<{k}>{escape(v)}</{k}>" for k, v in values.items())
        return 200, {"Content-Type": "text/xml"}, _envelope(
            f'<u:{action}Response xmlns:u="{kind}">{fields}</u:{action}Response>')


def _envelope(body: str) -> str:
    return ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            f"<s:Body>{body}</s:Body></s:Envelope>")


# ── OpenWrt: JSON-RPC of the package luci-mod-rpc ─────────────────────────────

class OpenWrt(_WebRouter):
    user = "root"
    installed = True        # False: the package luci-mod-rpc is missing, as on a new router

    def handle(self, request):
        url = urlparse(request.path)
        if not self.installed:
            return 404, {}, "Not Found"
        call = json.loads(request.body)
        if url.path == "/cgi-bin/luci/rpc/auth":
            good = call == {"method": "login", "params": [self.user, PASSWORD]}
            self.refused += not good
            return self._result("a1b2c3" if good else None)
        if parse_qs(url.query).get("auth") != ["a1b2c3"]:
            return 403, {}, "Forbidden"
        where = url.path.rsplit("/", 1)[-1], call["method"]
        if where == ("sys", "exec"):
            return self._result("23.05.3\n")
        if where == ("ip", "neighbors"):
            # Linux calls a device "reachable" for half a minute after it last answered, then "stale".
            def entry(ip, mac, state, dev="br-lan"):
                flags = {name: name == state for name in ("reachable", "stale", "delay", "probe", "failed",
                                                          "incomplete", "noarp", "permanent")}
                return {"dest": ip, "dev": dev, "family": 4, "router": False, "proxy": False, **flags,
                        **({"mac": mac} if mac else {})}
            return self._result([
                entry(*NAS[:2], "reachable"), entry(*PHONE[:2], "stale"), entry(*LAPTOP[:2], "delay"),
                entry("192.168.1.99", "00:00:5E:AA:BB:99", "failed"), entry("192.168.1.98", "", "incomplete"),
                entry(PROVIDER, "00:00:5E:AA:BB:97", "reachable", dev="wan")])
        if where == ("uci", "get_all"):
            return self._result({"cfg0a": {".type": "host", "name": NAS[2], "mac": NAS[1], "ip": NAS[0]},
                                 "lan": {".type": "dhcp", "interface": "lan"}})
        return 200, {}, json.dumps({"id": None, "result": None,
                                    "error": {"code": -32601, "message": "Method not found."}})

    @staticmethod
    def _result(value):
        return 200, {"Content-Type": "application/json"}, json.dumps({"id": None, "result": value, "error": None})


# ── Ubiquiti UniFi OS (UDM, Cloud Key Gen2+): HTTPS with a certificate of its own ─

class UniFi(_WebRouter):
    user = "admin"
    second_code = False         # True: a Ubiquiti account, which asks for a code from the phone

    def handle(self, request):
        if request.path == "/api/auth/login":
            if json.loads(request.body) != {"username": self.user, "password": PASSWORD}:
                self.refused += 1
                return 403, {}, json.dumps({"code": "AUTHENTICATION_FAILED_INVALID_CREDENTIALS",
                                            "message": "Invalid username or password"})
            if self.second_code:
                return 499, {}, json.dumps({"errors": ["ubic_2fa_token required"], "token": "UBIC_2FA=t; Path=/"})
            return 200, {"Set-Cookie": "TOKEN=t0k3n; Path=/; Secure; HttpOnly", "X-CSRF-Token": "c5rf"}, "{}"
        if "TOKEN=t0k3n" not in request.headers.get("Cookie", ""):
            return 401, {}, json.dumps({"error": {"code": 401, "message": "Unauthorized"}})
        if request.path == "/proxy/network/api/self/sites":
            return self._data([{"_id": "1", "name": "default", "desc": "Home"}])
        if request.path == "/proxy/network/api/s/default/stat/sta":
            common = {"ap_mac": "78:8a:20:00:00:01", "essid": "home"}
            return self._data([
                {"mac": NAS[1].lower(), "ip": NAS[0], "hostname": NAS[2], "is_wired": True, "sw_mac": "78:8a:20:00:00:02"},
                {"mac": PHONE[1].lower(), "ip": PHONE[0], "name": PHONE[2], "is_wired": False, "radio": "na", **common},
                {"mac": LAPTOP[1].lower(), "ip": LAPTOP[0], "hostname": LAPTOP[2], "is_wired": False, "radio": "ng", **common},
            ])
        if request.path == "/proxy/network/api/s/default/stat/health":
            return self._data([{"subsystem": "wlan", "status": "ok"},
                               {"subsystem": "wan", "status": "ok", "wan_ip": WAN_IP, "num_sta": 3}])
        return 404, {}, "{}"

    @staticmethod
    def _data(rows: list):
        return 200, {"Content-Type": "application/json"}, json.dumps({"meta": {"rc": "ok"}, "data": rows})


# ── Synology SRM: the calls of its own web interface, on port 8001 (HTTPS, own certificate) or 8000 ─
# Names, versions and fields as two public libraries use them against real routers: synology-srm (Home
# Assistant's) and synology-srm-nodejs-api (SRM 1.3.1).

class Synology(_WebRouter):
    user = "admin"
    second_code = False         # True: the account has 2-step verification
    knows_connection = True     # False: an SRM without the question for the internet address

    def __init__(self, certificate: tuple | None = None):
        self.open_sessions = 0
        super().__init__(certificate)

    def handle(self, request):
        url = urlparse(request.path)
        form = {name: values[0] for name, values in parse_qs(request.body or url.query).items()}
        call = form.get("api"), form.get("method")
        if url.path == "/webapi/auth.cgi" and form.get("method", "").lower() == "login":
            if (form.get("account"), form.get("passwd")) != (self.user, PASSWORD):
                self.refused += 1
                return self._error(400)
            if self.second_code:
                return self._error(403)
            self.open_sessions += 1
            return self._data({"sid": "Zs1d"})
        if request.headers.get("Cookie") != "id=Zs1d" and form.get("_sid") != "Zs1d":
            return self._error(119)
        if url.path == "/webapi/auth.cgi" and call == ("SYNO.API.Auth", "Logout"):
            self.open_sessions -= 1
            return self._data(None)
        if call == ("SYNO.Core.Network.Router.ConnectionStatus", "get") and self.knows_connection:
            return self._data({"ipv4": {"conn_status": "normal", "ifname": "eth0", "ip": WAN_IP, "pppoe": False,
                                        "vpn_profile": ""},
                               "ipv6": {"conn_status": "not available", "ifname": "", "ip": "", "pppoe": True}})
        if call == ("SYNO.Core.Network.NSM.Device", "get"):
            def device(who, online=True, **more):
                ip, mac, name = who
                return {"dev_type": "default", "hostname": name, "ip6_addr": "", "ip_addr": ip, "mac": mac.lower(),
                        "is_online": online, "is_wireless": "band" in more, "mesh_node_id": 0 if online else -1, **more}
            return self._data({"devices": [
                device(NAS), device(PHONE, band="5G", max_rate=866, signalstrength=78),
                device(LAPTOP, band="2.4G", max_rate=86, signalstrength=49),
                device(("192.168.1.99", "00:00:5E:AA:BB:99", "old-printer"), online=False)]})
        return self._error(102)

    @staticmethod
    def _data(value):
        return 200, {"Content-Type": "application/json"}, json.dumps({"data": value, "success": True})

    @staticmethod
    def _error(code: int):
        return 200, {"Content-Type": "application/json"}, json.dumps({"error": {"code": code}, "success": False})


# ── Netgear (Nighthawk, Orbi): SOAP on port 5000 ─────────────────────────────

class Netgear(_WebRouter):
    detailed_list = True        # False: an older model, which has only the short list

    def handle(self, request):
        action = request.headers["Soapaction"].strip('"').split("#")[1]
        if action == "SOAPLogin":
            if f"<Password>{PASSWORD}</Password>" not in request.body:
                self.refused += 1
                return self._soap(action, code="401")
            return self._soap(action, headers={"Set-Cookie": "sess=abc"})
        if request.headers.get("Cookie") != "sess=abc":
            return self._soap(action, code="401")
        if action == "GetInfo" and "WANIPConnection" in request.headers["Soapaction"]:
            return self._soap(action, f"<NewEnable>1</NewEnable><NewExternalIPAddress>{WAN_IP}</NewExternalIPAddress>")
        if action == "GetInfo":
            return self._soap(action, "<ModelName>RAX80</ModelName><Firmwareversion>V1.0.5.126</Firmwareversion>")
        if action == "GetAttachDevice":
            rows = "".join(f"@{n};{ip};{name};{mac};{link};866;80;Allow" for n, ((ip, mac, name), link) in
                           enumerate(((NAS, "wired"), (PHONE, "wireless"), (LAPTOP, "wireless")), 1))
            return self._soap(action, f"<NewAttachDevice>3{rows}</NewAttachDevice>")
        if action == "GetAttachDevice2" and self.detailed_list:
            devices = "".join(
                f"<Device><IP>{ip}</IP><Name>{name}</Name><NameUserSet>false</NameUserSet><MAC>{mac}</MAC>"
                f"<ConnectionType>{link}</ConnectionType><SSID></SSID><Linkspeed>866</Linkspeed>"
                "<SignalStrength>80</SignalStrength><AllowOrBlock>Allow</AllowOrBlock><DeviceType>20</DeviceType>"
                "<DeviceModel></DeviceModel><ConnAPMAC></ConnAPMAC></Device>"
                for (ip, mac, name), link in ((NAS, "wired"), (PHONE, "5GHz"), (LAPTOP, "2.4GHz")))
            return self._soap(action, f"<NewAttachDevice>{devices}</NewAttachDevice>")
        return self._soap(action, code="501")

    @staticmethod
    def _soap(action: str, fields: str = "", code: str = "000", headers: dict | None = None):
        return 200, {"Content-Type": "text/xml", **(headers or {})}, (
            '<?xml version="1.0"?><soap-env:Envelope xmlns:soap-env="http://schemas.xmlsoap.org/soap/envelope/">'
            f'<soap-env:Body><m:{action}Response xmlns:m="urn:NETGEAR-ROUTER:service:DeviceInfo:1">{fields}'
            f"</m:{action}Response><ResponseCode>{code}</ResponseCode></soap-env:Body></soap-env:Envelope>")


# ── ASUSWRT: login.cgi and appGet.cgi, as the ASUS Router app uses them ──────

class AsusWrt(_WebRouter):
    """After five wrong passwords it lets nobody in, and ASUS points to a factory reset (its FAQ 1045119)."""
    user = "admin"
    other_answer: dict | None = None        # to every sign-in, in place of the usual one
    _NVRAM = {"serial_no": "N1ID00000", "label_mac": "04:42:1A:00:00:01", "lan_hwaddr": "04:42:1A:00:00:01",
              "wan_hwaddr": "04:42:1A:00:00:01", "productid": "RT-AX88U", "firmver": "3.0.0.4", "buildno": "388",
              "extendno": "24762", "rc_support": "mssid 2.4G 5G update usbX2", "ss_support": "", "led_val": "1",
              "ledg_rgb1": "", "ledg_rgb2": "", "wan0_ipaddr": WAN_IP, "wan0_state_t": "2", "link_internet": "2"}

    def __init__(self):
        super().__init__()
        self.open_sessions = 0

    def handle(self, request):
        page = urlparse(request.path).path.lstrip("/")
        if page == "login.cgi":
            given = base64.b64decode(parse_qs(unquote(request.body))["login_authorization"][0]).decode()
            if self.other_answer:
                return 200, {}, json.dumps(self.other_answer)
            if self.refused >= 5:
                return 200, {}, json.dumps({"error_status": "11"})
            if given != f"{self.user}:{PASSWORD}":
                self.refused += 1
                return 200, {}, json.dumps({"error_status": "3"})
            self.open_sessions += 1
            return 200, {}, json.dumps({"asus_token": "t0k3n"})
        if "asus_token=t0k3n" not in request.headers.get("Cookie", ""):
            return 200, {}, json.dumps({"error_status": "2"})
        if page == "Logout.asp":
            self.open_sessions -= 1
            return 200, {}, json.dumps({"error_status": "8"})
        if page == "update_clients.asp":        # newer firmware: the page loads the list with a hook
            return 200, {}, "originData = httpApi.hookGet('get_clientlist')"
        if page != "appGet.cgi":
            return 404, {}, ""
        hooks = unquote(request.body).partition("hook=")[2]
        answer = {name: self._NVRAM.get(name, "") for name in re.findall(r"nvram_get\((\w+)\)", hooks)}
        if "get_clientlist(" in hooks or "get_clientlist()" in hooks:
            answer["get_clientlist"] = {"maclist": [NAS[1], PHONE[1], LAPTOP[1]], "ClientAPILevel": "5", **{
                mac: {"mac": mac, "ip": ip, "name": name, "nickName": "", "vendor": "", "isWL": band, "isOnline": "1",
                      "isGN": "", "ipMethod": "DHCP", "internetMode": "allow", "internetState": "1", "rssi": "-50"}
                for (ip, mac, name), band in ((NAS, "0"), (PHONE, "2"), (LAPTOP, "1"))}}
        if "get_clientlist_from_json_database" in hooks:
            answer["get_clientlist_from_json_database"] = {}
        return 200, {"Content-Type": "application/json"}, json.dumps(answer)


# ── MikroTik RouterOS: the binary API on port 8728 ───────────────────────────

class MikroTik:
    user = "admin"
    lan = "10.0.0.1/24"         # not the factory setting 192.168.88.1

    def __init__(self):
        router = self
        self.open_sessions = self.refused = 0

        class _Session(socketserver.StreamRequestHandler):
            def handle(self):
                router.open_sessions += 1
                try:
                    self._talk()
                finally:
                    router.open_sessions -= 1

            def _talk(self):
                signed_in = False
                while (words := self._read()) is not None:
                    tag = next((w for w in words if w.startswith(".tag=")), "")
                    values = dict(w[1:].split("=", 1) for w in words[1:] if w.startswith("="))
                    if words[0] == "/login":
                        signed_in = values == {"name": router.user, "password": PASSWORD}
                        router.refused += not signed_in
                        rows, problem = [], "" if signed_in else "invalid user name or password (6)"
                    else:
                        rows, problem = router.rows(words[0]), "" if signed_in else "not logged in"
                    if problem:
                        self._write(["!trap", f"=message={problem}", tag])
                    for row in rows if not problem else ():
                        self._write(["!re", *(f"={k}={v}" for k, v in row.items()), tag])
                    self._write(["!done", tag])

            def _read(self):
                words = []
                while True:
                    size = self.rfile.read(1)
                    if not size:
                        return None
                    if not (length := size[0]):
                        return words
                    words.append(self.rfile.read(length).decode())      # no word here is over 127 bytes

            def _write(self, words):
                for word in [w.encode() for w in words if w] + [b""]:
                    self.wfile.write(bytes([len(word)]) + word)

        self._server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Session)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def rows(self, command: str) -> list[dict]:
        if command == "/ip/address/print":
            return [{".id": "*1", "address": self.lan, "network": "10.0.0.0", "interface": "bridge"},
                    {".id": "*2", "address": f"{WAN_IP}/24", "network": "81.2.69.0", "interface": "ether1",
                     "dynamic": "true"}]
        if command == "/ip/dhcp-server/lease/print":
            leases = [{".id": f"*{n}", "address": ip, "mac-address": mac, "host-name": name, "status": "bound"}
                      for n, (ip, mac, name) in enumerate((NAS, PHONE, LAPTOP), 1)]
            return [*leases, {".id": "*9", "address": "192.168.1.99", "mac-address": "00:00:5E:AA:BB:99",
                              "status": "waiting"}]
        if command == "/ip/arp/print":
            return [{".id": "*1", "address": NAS[0], "mac-address": NAS[1], "interface": "bridge"}]
        if command == "/system/resource/print":
            return [{"uptime": "1w3d2h5m7s", "version": "7.16.1 (stable)", "board-name": "hAP ax3"}]
        return []

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def own_certificate(folder) -> tuple[str, str]:
    """(certificate, key) files of a router that made its own certificate."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "unifi.local")])
    start = datetime.datetime(2020, 1, 1)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                   .serial_number(1).not_valid_before(start).not_valid_after(start.replace(year=2049))
                   .sign(key, hashes.SHA256()))
    (folder / "router.crt").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    (folder / "router.key").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(folder / "router.crt"), str(folder / "router.key")
