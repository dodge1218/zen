"""Packet metadata collector executed in the smoke container's network namespace."""

import collections
import ipaddress
import json
import signal
import socket
import struct

MAX_DESTINATIONS = 256
PACKET_OUTGOING = 4
ETH_P_ALL = 3


def destination(packet: bytes):
    if not packet:
        return None
    version = packet[0] >> 4
    if version == 4 and len(packet) >= 20:
        protocol, address = packet[9], packet[16:20]
        offset = (packet[0] & 15) * 4
        if offset < 20 or struct.unpack_from("!H", packet, 6)[0] & 0x1FFF:
            offset = len(packet)
    elif version == 6 and len(packet) >= 40:
        protocol, address, offset = packet[6], packet[24:40], 40
    else:
        return None
    port = None
    if protocol in (6, 17) and len(packet) >= offset + 4:
        port = struct.unpack_from("!H", packet, offset + 2)[0]
    return str(ipaddress.ip_address(address)), protocol, port


def main():
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    counts = collections.Counter()
    total = 0
    unlisted = 0
    with socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(ETH_P_ALL)) as capture:
        capture.settimeout(0.2)
        print("ready", flush=True)
        while running:
            try:
                packet, address = capture.recvfrom(64)
            except TimeoutError:
                continue
            if address[2] != PACKET_OUTGOING:
                continue
            target = destination(packet)
            if target is None:
                continue
            total += 1
            if target in counts or len(counts) < MAX_DESTINATIONS:
                counts[target] += 1
            else:
                unlisted += 1
        # Linux SOL_PACKET / PACKET_STATISTICS. Reading resets the counter.
        _, dropped = struct.unpack("=II", capture.getsockopt(263, 6, 8))
    print(json.dumps({
        "outgoing_ip_packets": total,
        "kernel_drops": dropped,
        "unlisted_packets": unlisted,
        "destinations": [
            {"ip": ip, "protocol": protocol, "port": port, "packets": count}
            for (ip, protocol, port), count in counts.most_common()
        ],
    }), flush=True)


if __name__ == "__main__":
    main()
