"""
NetSentinel's own packet code: what it reads from the network adapter, and the few frames it sends.

Windows and macOS use it inside the app, through Npcap or libpcap. On Linux it can also run as a small
program of its own, the only one that needs a right: the window asks it in JSON lines and never runs as
root (docs/spikes/linux-network-helper.md).

A leaf: nothing here imports from modules/, ui/ or workers/, so the helper stays small and carries no
window, no database and no plugin.
"""

PROTOCOL = 1     # goes up when an old window would misread a new helper
