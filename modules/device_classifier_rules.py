"""
Device-type classification rules — the _RULES table only.

Split out of device_classifier.py to keep that module inside the RULE-AH1 780-line
budget; the split this file performs is the one tests/test_module_loc.py has named
as the intended one for device_classifier.py since the 600 -> 780 raise.

Pure data. No logic lives here: device_classifier.py owns rule EVALUATION, this
file owns the rule TABLE, so a new device signature is a one-entry data edit that
never touches scoring.

The order is the order of evidence (RULE-ID5), and the first match wins:

1. what the device calls itself        "NPI3C5282", "LAPTOP-AB12CD3", "Annas-iPad"
2. what its answers say                open ports, operating system
3. who made it                         only for makers of one kind of thing
"""

from __future__ import annotations

from modules.device_types import (
    TYPE_SMART_BULB,
    TYPE_SMART_PLUG,
    TYPE_SMART_SPEAKER,
    TYPE_SMART_THERMOSTAT,
)

# This file is pure data, so its lists are read only by their importer
# (device_classifier.py) and never in their own module. CodeQL's
# py/unused-global-variable counts a cross-file import as no use at all and
# names __all__ as the way to declare the export deliberate (RULE-LINT6).
__all__ = ["MESH_NAME", "_RULES"]


# ── How a rule is written ─────────────────────────────────────────────────────

# A rule is a dict with at least one of:
#   hostname_re — matched against own_name(): lower case, "-" between the words, no domain
#   vendor_re   — matched against the maker, lower case. Beside a hostname_re or os_re it only
#                 adds confidence: a phone hides its maker behind a private address
#   vendor_gate — the same, but the rule needs it: "P110" is a plug if TP-Link made it
#   ports       — set of port numbers; ALL must be present in open_ports
#   any_ports   — set of port numbers; ANY one must be present in open_ports
#   os_re       — regex matched against lowercase os_family string
# and always:
#   label       — the device-type string to return
# Optional:
#   platform    — the name gives away the software, not the product: an "android-1a2b3c" can be
#                 a phone or a TV, so what the device answers counts for more
#
# A word in a name needs its edges. "nest" is in Ernest, "hub" in github, "nas" in Jonas, "ep10"
# in sleep10. tests/test_typical_devices_golden.py has the names of people that must stay people.

# Mesh points that say so themselves. Also asked for the router itself: a Deco that is the
# gateway is still shown as a mesh point if that is its name.
MESH_NAME = (
    r"\beero\b|\bdeco(?=-|$|[a-z]{0,2}\d)|\borbi\b|^rb[rs]\d{2,3}\b|\bvelop\b|\bnest-?wifi\b"
    r"|\bgoogle-?wifi\b|\bzen-?wifi\b|\bamplifi\b|\bmesh\b"
)

_BY_NAME: list[dict] = [
    # ── What people carry and work on ────────────────────────────────────────
    # First, because these are named after their owner: "Eeros-iPhone" is no mesh point and
    # "Alexas-Laptop" no speaker.
    {
        "label": "iPhone / iPad",
        "vendor_re": r"apple",
        "hostname_re": r"iphone(?!d)|(?<!l)ipad|\bipod\b",     # not "siphoned", not Swedish "slipad"
    },
    {
        "label": "Wearable",
        "vendor_re": r"apple|samsung|google|garmin|fitbit|huawei",
        "hostname_re": r"apple-?watch|\b(galaxy|pixel|huawei|oneplus)-?watch|\bfitbit\b|\bgarmin\b|\bamazfit",
    },
    {
        "label": "macOS Device",
        "vendor_re": r"apple",
        "hostname_re": r"macbook|\bmbp\b|\bimac(?![a-z])|\bmac-?(mini|studio|pro)\b|-mac$",
    },
    {
        "label": "Tablet",
        "hostname_re": r"\bsm-[tx]\d{3}|\bgalaxy-?tab|\bpixel-?tablet|\btablet\b|\bmediapad|\bmatepad",
    },
    {
        "label": "Tablet",
        "vendor_re": r"amazon",
        "hostname_re": r"\bfire-?hd-?\d*\b|\bkindle(?![a-z])",
    },
    {
        # The names Windows gives a PC by itself: 7 or 8 characters after the dash, 11 on a server.
        "label": "Windows PC",
        "hostname_re": r"^(desktop|laptop)-(?=[a-z0-9]*\d)[a-z0-9]{6,8}$|^win-(?=[a-z0-9]*\d)[a-z0-9]{11}$",
    },
    {
        "label": "Computer / Workstation",
        "hostname_re": r"\bpc\d*\b|laptop|\bdesktop|\bnotebook\b|\bworkstation\b|\bhtpc\b|\bnuc(?![a-z])|^tower$",
    },
    {
        "label": "Computer / Workstation",
        "hostname_re": r"\bthinkpad|\bthinkcentre|\bideapad|\boptiplex|\blatitude-?\d|\belitebook|\bprobook"
                       r"|\bzbook|\bzenbook|\bvivobook|\bgalaxy-?book|\bchromebook|^surface\b",
    },
    # ── TV, before the phones: "android-tv" ──────────────────────────────────
    {
        # Anchored: unanchored "tv" matched "natverk-printer" (Swedish for "network").
        "label": "Smart TV",
        "vendor_re": r"samsung|\blg\b|sony|tcl|hisense|vizio|panasonic|philips|roku|tivo|nvidia|skyworth|changhong|konka"
                     r"|apple|amazon",
        "hostname_re": r"\btv(?![a-z])|(smart|android|google|apple|fire|roku|web-?os)-?tv",
    },
    {
        "label": "Smart TV",
        "hostname_re": r"(samsung|lg|sony|philips|panasonic|hisense|tcl|toshiba|sharp|vizio)-?tv|\blg-?web-?os"
                       r"|\bbravia|\bviera\b|\baquos\b",
    },
    {
        "label": "Smart TV",
        "hostname_re": r"\broku\b|\bshield\b",
    },
    # ── Phones ───────────────────────────────────────────────────────────────
    {
        "label": "Android Device",
        "vendor_re": r"samsung|oneplus|google|xiaomi|oppo|vivo|realme|motorola|lenovo|honor|meizu|nubia|huawei",
        "hostname_re": r"\bgalaxy|\bpixel(?![a-z])|\boneplus|\bredmi|\bpoco\b|\bfairphone|\bxperia|\bmoto-?[egz]\d*\b",
    },
    {
        # Samsung model numbers (SM-G/SM-A/SM-S phones; SM-T and SM-X already caught by Tablet).
        "label": "Android Device",
        "vendor_re": r"samsung",
        "hostname_re": r"\bsm-[a-z]\d{2,}",
    },
    # ── Games consoles ───────────────────────────────────────────────────────
    {
        "label": "Games Console",
        "vendor_re": r"sony|microsoft|nintendo",
        "hostname_re": r"\bps[2-5](?![a-z])|\bplaystation|\bxbox|\bnintendo|\bwii(?![a-z])|\bsteam-?deck",
    },
    # ── Printers ─────────────────────────────────────────────────────────────
    {
        # None of these collide with a person's name. A 3D printer prints no paper, a Sprinter is a van.
        "label": "Print Server",
        "vendor_re": r"\bhp\b|hewlett.packard|brother|canon|epson|lexmark|ricoh|xerox|kyocera|konica|samsung",
        "hostname_re": r"(?<!3d-)(?<!s)printer|laserjet|officejet|deskjet|photosmart|\bmfp\b|\bmfc-?[jl]\d|\becotank\b|\bpixma\b"
                       r"|\bprint-?(srv|server)\b",
    },
    {
        # Factory names: a few letters and the end of the address, or all of it.
        # HP, Brother, Epson, Canon, Lexmark, Xerox, Konica Minolta, Ricoh.
        "label": "Print Server",
        "vendor_re": r"\bhp\b|hewlett.packard|brother|canon|epson|lexmark|ricoh|xerox|kyocera|konica",
        "hostname_re": r"^npi[0-9a-f]{6}|^hp([0-9a-f]{6}){1,2}$|^br[nw][0-9a-f]{12}|^epson-?(?=[0-9a-f]*\d)[0-9a-f]{6}"
                       r"|^canon-?(?=[0-9a-f]*\d)[0-9a-f]{6}|^et[0-9a-f]{12}$|^xrx[0-9a-f]{12}|^km[0-9a-f]{6}$|^rnp[0-9a-f]{12}",
    },
    # ── Servers ──────────────────────────────────────────────────────────────
    {
        # Anchored: unanchored "nas" matched "Jonas" and "Nasrin". The negative
        # lookahead keeps "nas1"/"nas-01" working while rejecting "nasrin" --
        # a plain \b would also reject "nas1", since a digit is a word char.
        "label": "File / NAS Server",
        "vendor_re": r"synology|qnap|western digital|netgear",
        "hostname_re": r"\bnas(?![a-z])|^nas[0-9a-f]{6}$|\bdisk-?station|\brack-?station|\bready-?nas|\bmy-?cloud",
    },
    {
        "label": "File / NAS Server",
        "vendor_re": r"synology|qnap|buffalo",
        "hostname_re": r"\btrue-?nas|\bfree-?nas|\bunraid|\bopenmediavault|\bsynology|\bqnap|\b(link|tera)-?station"
                       r"|^ds\d{3,4}(plus|\+|j|play|slim)?\b|^ts-\d{3}",
    },
    {
        # Anchored: unanchored "ad-" matched "iPad-2", "Brad-PC", "Vlad-PC" and
        # "Chad-Desktop", and an unanchored "dc" matches inside any word.
        "label": "Domain Controller",
        "hostname_re": r"\bdc\d*\b|\bdomain-?controller|\bad-|\bldap\b",
    },
    # ── Network gear ─────────────────────────────────────────────────────────
    {
        "label": "Mesh Network Node",
        "vendor_re": r"eero|google|tp.?link|asus|netgear|linksys|amazon",
        "hostname_re": MESH_NAME,
    },
    {
        # Tenda Nova, TP-Link and Mercusys Halo. Nova and Halo are also names.
        "label": "Mesh Network Node",
        "vendor_gate": r"tenda|tp.?link|mercusys|mercury communication",
        "hostname_re": r"\bnova\b|\bhalo\b",
    },
    {
        # UniFi access points; TP-Link, Netgear and AVM repeaters.
        "label": "Wireless Access Point",
        "vendor_re": r"ubiquiti|tp.?link|netgear|avm|asus",
        "hostname_re": r"^uap-|^u[67]-|\bnanohd\b|^eap-?\d{3}|^re\d{3}[a-z]?\b|^ex\d{4}|^tl-wa\d|^fritz[.-]repeater"
                       r"|\brepeater\b|\bextender\b|\baccess-?point\b",
    },
    {
        "label": "Network Switch",
        "vendor_re": r"ubiquiti|netgear|tp.?link|mikrotik|routerboard",
        "hostname_re": r"^usw-|^us-(8|16|24|48)\b|^gs\d{3}|^tl-s[gfx]\d|^(crs|css)\d{3}|\bmanaged-?switch\b",
    },
    {
        "label": "Router / Gateway",
        "vendor_re": r"ubiquiti|asus|netgear|tp.?link|avm|mikrotik|routerboard|linksys",
        "hostname_re": r"^udm|^udr\b|^ucg\b|^usg\b|^fritz\.box$|\bfritz-?box|^speedport|\bmikrotik|\barcher-?[a-z]{1,2}\d|^tl-wr\d"
                       r"|^rt-(n|ac|ax|be)\d|\bnighthawk\b|\bbt-?(home|smart)?-?hub|\bsuper-?hub\b|\brouter\b",
    },
    {
        "label": "Router / Gateway",
        "hostname_re": r"\bopen-?wrt|\bdd-?wrt|\bpfsense|\bopnsense",
    },
    # ── Smart home ───────────────────────────────────────────────────────────
    {
        "label": "Smart Home Hub / Display",
        "vendor_re": r"google|nest",
        "hostname_re": r"\bnest-?(hub|display)|\bhome-?hub\b|\bsmart-?display\b",
    },
    {
        "label": TYPE_SMART_SPEAKER,
        "vendor_re": r"amazon|google|nest|apple",
        "hostname_re": r"\bnest-?(mini|audio)|\bgoogle-?home|\bhome-?pod|\becho\b|\balexa\b",
    },
    {
        "label": "Smart Home Hub",
        "vendor_re": r"philips|signify|ikea|samsung|smartthings|athom|hubitat|lumi",
        "hostname_re": r"\bphilips-?hue|\bhue-?bridge|\btradfri|\bdirigera|\bsmart-?things|\bhome-?assistant|\bhomey\b"
                       r"|\bhubitat|\bhomebridge\b|\bhub\b",
    },
    {
        "label": TYPE_SMART_THERMOSTAT,
        "vendor_re": r"nest|google|ecobee|tado|honeywell|resideo",
        "hostname_re": r"\bnest-?therm|\becobee|\btado\b|\bthermostat|\bevohome",
    },
    {
        # Honeywell also builds for factories, so its thermostats go by their model.
        "label": TYPE_SMART_THERMOSTAT,
        "vendor_gate": r"honeywell|resideo",
        "hostname_re": r"\btcc-?\d|\bhz-?therm|\bth\d{4}|\blyric\b|\bt[6-9]\d{3}-",
    },
    {
        "label": "Video Doorbell / Intercom",
        "vendor_re": r"\bring\b|nest|google|amazon|doorbird",
        "hostname_re": r"doorbell|\bdoorbird|^ring-(?=[0-9a-f]*\d)[0-9a-f]{6}",
    },
    {
        # Anchored: unanchored "cam" matched "Camilla". "camera"/"ipcam" stay
        # unanchored -- they are long enough not to collide.
        "label": "IP Camera",
        "vendor_re": r"tp.?link|reolink|hikvision|dahua|ubiquiti|google|nest|wyze|arlo",
        "hostname_re": r"\bcam(?![a-z])|camera(?![a-rt-z])|(ip|web)-?cam\b|\bwyze-?cam|\bdvr\b|\bnvr\b|\bcctv\b|\breolink|^rlc-?\d"
                       r"|\bhikvision|\btapo-c\d{3}|^c\d{3}-[0-9a-f]{6}$|^uvc-",
    },
    {
        # Shelly's sensors, before its plugs: shellyht-…, shellyflood-…, shellydw2-….
        "label": "IoT Device",
        "vendor_re": r"espressif|allterco|shelly",
        "hostname_re": r"^shelly-?(plus|pro)?-?(ht|flood|dw|smoke|gas|motion|button|blu|uni\b|uni-|i[34]|ix3|trv)",
    },
    {
        "label": TYPE_SMART_BULB,
        "vendor_re": r"espressif|allterco|shelly|lifx|yeelink|\bwiz\b|signify|tp.?link",
        "hostname_re": r"^shelly-?(plus|pro)?-?(dimmer|bulb|colorbulb|vintage|duo|rgbw)|\blifx|\byeelight|\byeelink"
                       r"|^wiz-[0-9a-f]{6}|\bsmart-?bulb\b|^kl1\d{2}\b|^lb1\d{2}\b",
    },
    {
        "label": TYPE_SMART_PLUG,
        "vendor_re": r"espressif|allterco|shelly",
        "hostname_re": r"^shelly-?(plus|pro|plug|switch|em|3em|\d)",
    },
    {
        # TP-Link Kasa: the factory name is the model number.
        "label": TYPE_SMART_PLUG,
        "vendor_re": r"tp.?link|kasa|belkin",
        "hostname_re": r"\bkasa-?plug|\bhs[1-3]\d{2}\b|\bkp\d{3}\b|\bep\d{2}\b|\btapo-p\d{3}|\bsmart-?plug|\bplug\b|\bwemo\b",
    },
    {
        "label": TYPE_SMART_PLUG,
        "vendor_gate": r"tp.?link",
        "hostname_re": r"^p1\d{2}m?\b",
    },
    {
        "label": TYPE_SMART_BULB,
        "vendor_gate": r"tp.?link",
        "hostname_re": r"^l[569]\d{2}\b",
    },
    {
        "label": "IoT Device",
        "vendor_re": r"roborock|dreame|ecovacs|irobot|xiaomi|tuya|netatmo|espressif",
        "hostname_re": r"\btasmota|\bsonoff|\bwled|\btuya|\broborock|\bdreame\b|\bdeebot|\becovacs|\broomba|\birobot|\bvacuum\b"
                       r"|-miio\d*$|\bnetatmo|\bsmart-?meter\b|\bwallbox\b",
    },
    # ── Sound and picture ────────────────────────────────────────────────────
    {
        "label": "Smart Speaker / Audio",
        "vendor_re": r"google|sonos|bose|d&m|denon|marantz|yamaha|onkyo|harman",
        "hostname_re": r"\bsonos(?!k)|\bchromecast-?audio|\bdenon\b|\bmarantz|\bonkyo|\byamaha|\bbose\b|\bsoundtouch|\bsound-?bar"
                       r"|\bavr(?![a-z])|\bbluesound|\bvolumio",
    },
    {
        "label": "Streaming Stick",
        "vendor_re": r"amazon|google|roku|nvidia",
        "hostname_re": r"\bchromecast|\bfire-?stick|\bgoogle-?cast\b|\bstreamer\b|\bcast-?device|\bmi-?box\b",
    },
    # ── Computers without a screen ───────────────────────────────────────────
    {
        "label": "Single Board Computer",
        "vendor_re": r"raspberry",
        "hostname_re": r"raspberry-?pi|\brpi\d*\b|\bocto-?pi\b|\bocto-?print\b|\blibreelec|\bdietpi|\barmbian|\borange-?pi"
                       r"|\bbanana-?pi|\bodroid|\brock-?pi",
    },
    {
        "label": "VoIP Phone / ATA",
        "vendor_re": r"cisco|polycom|yealink|grandstream|snom|gigaset",
        "hostname_re": r"^se[pc][0-9a-f]{12}|\byealink|\bgrandstream|\bpolycom|\bsnom|\bvoip|\bip-?phone",
    },
    {
        "label": "Web / App Server",
        "hostname_re": r"\bserver\b|\bhome-?server\b|\bsrv-?\d*\b|\bpve\d*\b|\bproxmox|\besxi\d*\b|\bdocker\d*\b"
                       r"|\bnextcloud|\bpi-?hole\b|\bplex\b|\bjellyfin\b",
    },
    # ── The name gives away the software only ────────────────────────────────
    {
        "label": "Android Device",
        "vendor_re": r"samsung|oneplus|google|xiaomi|oppo|vivo|realme|motorola|lenovo|honor|meizu|nubia|huawei",
        "hostname_re": r"\bandroid",
        "platform": True,
    },
    {
        # What an Echo, a Fire tablet and a Fire TV call themselves.
        "label": "IoT Device",
        "vendor_re": r"amazon",
        "hostname_re": r"^amazon-(?=[0-9a-f]*\d)[0-9a-f]{6,}$",
        "platform": True,
    },
    {
        "label": "IoT Device",
        "vendor_re": r"espressif",
        "hostname_re": r"^esp-?(32|8266)|^esp-?(?=[0-9a-f]*\d)[0-9a-f]{6}|\besphome",
        "platform": True,
    },
    {
        "label": "Linux / Unix Host",
        "hostname_re": r"^(ubuntu|debian|fedora|centos|kali|arch-?linux|linux-?mint|manjaro|opensuse|nixos|linux)(?![a-z])",
        "platform": True,
    },
]

_BY_ANSWERS: list[dict] = [
    {
        "label": "Domain Controller",
        "ports": {389, 445, 88},
    },
    {
        "label": "IP Camera",
        "any_ports": {554, 8554},
    },
    {
        "label": "File / NAS Server",
        "ports": {445, 548},
    },
    {
        "label": "Mail Server",
        "any_ports": {25, 465, 587},
        "any_ports_b": {110, 143, 993, 995},
    },
    {
        "label": "Print Server",
        "any_ports": {631, 9100},
    },
    # Nest: port 9543 is the thermostat's local API; 554 and 8443 are video streams.
    {
        "label": TYPE_SMART_THERMOSTAT,
        "vendor_re": r"\bnest\b",
        "any_ports": {9543},
    },
    {
        "label": "Video Doorbell / Intercom",
        "vendor_re": r"\bnest\b",
        "any_ports": {554, 8443},
    },
    # TP-Link smart plugs (Kasa/Tapo) share the tp-link OUI with routers.
    # Port 9999 is the Kasa local-control API — not open on routers.
    {
        "label": TYPE_SMART_PLUG,
        "vendor_re": r"tp.?link|kasa",
        "any_ports": {9999},
    },
    {
        "label": "IoT Device",
        "any_ports": {1883, 8883},
    },
    {
        "label": "Windows PC",
        "os_re": r"windows",
        "any_ports": {445, 3389, 5900},
    },
    {
        "label": "Windows PC",
        "os_re": r"windows",
    },
    {
        "label": "macOS Device",
        "os_re": r"macos",
    },
    {
        "label": "macOS Device",
        "vendor_re": r"apple",
        "any_ports": {548, 5900, 22},
    },
    {
        "label": "Router / Gateway",
        "any_ports": {80, 443, 8080, 8443},
        "vendor_re": r"asus|netgear|tp.?link|d.?link|linksys|belkin|arris|motorola|sagemcom|technicolor|fritz|avm|huawei|zte|xiaomi"
                     # Chinese-market routers and operator ONTs (regional plan 6.4); names as the
                     # OUI database writes them — "mercury communication", not "Mercury Systems".
                     r"|h3c|tenda technology|mercury communication|phicomm|netis technology"
                     r"|fiberhome telecommunication",
    },
    {
        # Chip/component vendors (Liteon, Realtek, Azurewave, etc.) whose OUI
        # appears on a router's WiFi card rather than the router brand's OUI.
        # Presence of a web admin port is strong evidence this is router hardware.
        "label": "Router / Gateway",
        "vendor_re": r"liteon|realtek semiconductor|azurewave|alps electric|murata|fn-link|ampak|ralink technology",
        "any_ports": {80, 443, 8080, 8443},
    },
    {
        "label": "Network Switch",
        "vendor_re": r"netgear|d.?link|trendnet|extreme networks|h3c|ruijie",
        "any_ports": {23, 22, 80, 443},
    },
    {
        "label": "Web / App Server",
        "ports": {80, 443},
        "os_re": r"linux",
    },
    {
        "label": "Linux / Unix Host",
        "os_re": r"linux",
        "any_ports": {22},
    },
    {
        "label": "VoIP Phone / ATA",
        "any_ports": {5060, 5061},
    },
    {
        "label": "Industrial / ICS Device",
        "any_ports": {102, 502, 4840, 20000},
    },
    {
        "label": "Network Device",
        "os_re": r"network device|router|switch",
    },
]

# Who made it decides only where the maker builds one kind of thing. Absent on purpose, because
# they build many: Apple, Google, Amazon, Samsung, LG, Sony, Microsoft, HP, ASUS, TP-Link, Netgear,
# Ubiquiti, Huawei, Xiaomi, Philips, Sharp, Bosch, Buffalo. A wrong answer is worse than none, and
# the maker is shown beside it anyway.
_BY_BRAND: list[dict] = [
    {
        "label": "Router / Firewall",
        "vendor_re": r"cisco|juniper|fortinet|palo alto|mikrotik|routerboard|netgate|sonicwall|zyxel|draytek",
    },
    {
        "label": "Wireless Access Point",
        "vendor_re": r"ruckus|\baruba\b|meraki|cambium|engenius|aerohive|ruijie",
    },
    {
        "label": "Mesh Network Node",
        "vendor_re": r"^eero\b",
    },
    {
        "label": "File / NAS Server",
        "vendor_re": r"synology|qnap|western digital|\bwd\b|drobo|asustor|terramaster",
    },
    {
        # Printer companies: on a LAN, a device carrying one of these OUIs is a
        # printer. "hp|hewlett.packard" was here too, which made every HP laptop
        # and server a Print Server -- HP's LAN presence is mostly not printers,
        # unlike Brother or Lexmark. HP needs corroboration: a name or a port.
        "label": "Print Server",
        "vendor_re": r"\bbrother\b|\bcanon\b|epson|lexmark|\bricoh\b|xerox|kyocera|konica",
    },
    {
        "label": "IP Camera",
        "vendor_re": r"hikvision|dahua|reolink|amcrest|\baxis\b|bosch security|hanwha|foscam|vivotek|uniview|tiandy"
                     r"|cp plus|ezviz",
    },
    {
        "label": "Video Doorbell / Intercom",
        "vendor_re": r"\bring\b|\barlo\b|doorbird|aiphone|\b2n\b",
    },
    {
        # Allterco Robotics manufactures the Shelly family (plugs, relays, dimmers).
        "label": TYPE_SMART_PLUG,
        "vendor_re": r"allterco|\bshelly\b",
    },
    {
        "label": TYPE_SMART_BULB,
        "vendor_re": r"lifx|yeelink|govee",
    },
    {
        "label": TYPE_SMART_THERMOSTAT,
        "vendor_re": r"ecobee|\btado\b",
    },
    {
        # The Hue bridge; its lamps have no address of their own.
        "label": "Smart Home Hub",
        "vendor_re": r"philips hue|philips lighting|smartthings|insteon|lutron|\bwink\b|\bhomey\b|\bathom\b|hubitat|lumi united",
    },
    {
        "label": "IoT Device",
        "vendor_re": r"espressif|\bparticle\b|arduino|\bseeed\b|sonoff|\bitead\b|tasmota|roborock|dreame|ecovacs|irobot|netatmo"
                     r"|\btuya\b",
    },
    {
        "label": "VoIP Phone / ATA",
        "vendor_re": r"polycom|yealink|grandstream|\bsnom\b|avaya|mitel|fanvil|sangoma",
    },
    {
        "label": "Industrial / ICS Device",
        "vendor_re": r"siemens|schneider|allen.?bradley|rockwell|honeywell|\bemerson\b|\babb\b|\bmoxa\b|advantech",
    },
    {
        "label": "Games Console",
        "vendor_re": r"sony interactive|playstation",
    },
    {
        "label": "Games Console",
        "vendor_re": r"nintendo",
    },
    {
        "label": "Streaming Stick",
        "vendor_re": r"\broku\b",
    },
    {
        "label": "Smart Speaker / Audio",
        "vendor_re": r"\bsonos\b|\bbose\b|d&m holdings|\bdenon\b|\bmarantz\b|\bonkyo\b",
    },
    {
        # Frontier Silicon makes the internet-radio / streaming-audio modules
        # inside other brands' speakers (Philips, Roberts, Pure, Hama), so the
        # IEEE vendor is the module maker and never the brand on the box. The
        # module only ever ships in audio products, which makes it a reliable
        # signal for the one thing this rule claims.
        "label": "Smart Speaker / Audio",
        "vendor_re": r"frontier silicon",
    },
    {
        "label": "Single Board Computer",
        "vendor_re": r"raspberry pi|raspberrypi",
    },
    {
        "label": "Wearable",
        "vendor_re": r"garmin|fitbit|polar electro|\bwhoop\b|\boura\b|suunto",
    },
    # ── Generic computer, by NIC vendor ───────────────────────────────────────
    # LAST in the list deliberately: this fills the gap where nothing more
    # specific matched, and must never pre-empt a hostname or port rule above.
    #
    # The most common device class on any network had no classification path at
    # all -- "Windows PC" needs os_re "windows" AND ports {445,3389,5900}, none
    # of which a passive scan has, so Intel/Dell/Lenovo NICs all came back
    # Unknown Device at confidence 0.0.
    #
    # Membership is the point, not the convenience: every vendor here puts its
    # OUI on client NICs and does NOT sell consumer routers, so the vendor alone
    # really is evidence of a computer. ASUSTek is deliberately absent -- it
    # sells motherboards and some of the most common home routers on the same
    # OUIs, so the vendor proves nothing about which. HP is absent for the same
    # reason (laptops, printers and servers).
    {
        "label": "Computer / Workstation",
        "vendor_re": r"\bdell\b|\blenovo\b|intel corporate|micro-star|giga-?byte|\basrock\b|"
                     r"\bclevo\b|\btoshiba\b|\bfujitsu\b|framework computer",
    },
]

_RULES: list[dict] = [*_BY_NAME, *_BY_ANSWERS, *_BY_BRAND]
