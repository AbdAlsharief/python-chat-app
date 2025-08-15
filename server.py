# -*- coding: utf-8 -*-
# Chat server (Python 2.7) with:
# - Multi-client via threads
# - LIST, MSG, BROADCAST, JOIN/GROUP, SENDFILE (filenames with spaces OK)
# - **Server-side console**: HELP, LIST, GROUPS, MSG, BROADCAST, KICK, EXIT

import socket
import threading
import sys
import os
import time

HOST = "0.0.0.0"
PORT = 50333

clients = {}   # client_id -> socket
groups  = {}   # group_name -> set(client_ids)
lock = threading.RLock()
stop_event = threading.Event()  # for graceful shutdown

def log(msg):
    print msg

def send_line(conn, text):
    try:
        try:
            data = (text + "\n").encode("utf-8")
        except:
            data = text + "\n"
        conn.sendall(data)
    except:
        pass

def recv_line(conn, maxlen=65536, timeout=None):
    try:
        conn.settimeout(timeout)
    except:
        pass
    buf, n = [], 0
    try:
        while n < maxlen:
            ch = conn.recv(1)
            if not ch:
                break
            buf.append(ch); n += 1
            if ch == '\n':
                break
    except:
        return None
    finally:
        try:
            conn.settimeout(None)
        except:
            pass
    if not buf:
        return None
    return ''.join(buf)

def add_client(client_id, conn):
    with lock:
        old = clients.get(client_id)
        if old and old is not conn:
            send_line(old, "INFO You were disconnected (duplicate login).")
            try: old.close()
            except: pass
        clients[client_id] = conn

def remove_client(client_id, conn):
    with lock:
        if clients.get(client_id) is conn:
            del clients[client_id]
        for gset in groups.values():
            gset.discard(client_id)

def list_clients():
    with lock:
        return sorted(clients.keys())

def list_clients_str():
    return ", ".join(list_clients())

def list_groups_snapshot():
    with lock:
        # return a shallow copy for printing
        return dict((g, sorted(list(members))) for g, members in groups.items())

def join_group(group, client_id):
    with lock:
        groups.setdefault(group, set()).add(client_id)

def send_private(target_id, text):
    with lock:
        c = clients.get(target_id)
    if c:
        send_line(c, text)
        return True
    return False

def send_broadcast(sender_id, text):
    with lock:
        conns = [c for cid, c in clients.items() if cid != sender_id]
    for c in conns:
        send_line(c, text)

def send_group(sender_id, group, text):
    with lock:
        members = set(groups.get(group, set()))
        conns = [clients[cid] for cid in members if cid != sender_id and cid in clients]
    for c in conns:
        send_line(c, text)

def get_conn_for(target_id):
    with lock:
        return clients.get(target_id)

# -------- File transfer (SENDFILE) ----------
def handle_sendfile(sender_id, raw_args, conn):
    """
    Header: SENDFILE <target_id> <filename> <size>
    Then exactly <size> raw bytes follow.
    Filenames may contain spaces.
    """
    if not raw_args:
        send_line(conn, "ERROR Usage: SENDFILE <target_id> <filename> <size>")
        return

    # Split off <target_id>
    parts = raw_args.split(' ', 1)
    if len(parts) < 2:
        send_line(conn, "ERROR Usage: SENDFILE <target_id> <filename> <size>")
        return
    target_id, rest = parts[0], parts[1]

    # From the END: <filename with spaces> and <size>
    if ' ' not in rest:
        send_line(conn, "ERROR Usage: SENDFILE <target_id> <filename> <size>")
        return
    filename_part, size_s = rest.rsplit(' ', 1)

    filename = filename_part.strip()
    try:
        size = int(size_s)
        if size < 0: raise ValueError()
    except:
        send_line(conn, "ERROR SENDFILE size must be integer")
        return

    dst = get_conn_for(target_id)
    send_line(conn, "INFO Receiving file (%d bytes) destined to %s..." % (size, target_id))

    # Announce to receiver
    if dst:
        try:
            send_line(dst, "FILEFROM %s %s %d" % (sender_id, filename, size))
        except:
            dst = None

    # Relay or drain bytes
    remain = size
    ok = True
    try:
        while remain > 0:
            chunk = conn.recv(min(4096, remain))
            if not chunk:
                ok = False
                break
            if dst:
                try:
                    dst.sendall(chunk)
                except:
                    dst = None
            remain -= len(chunk)
    except:
        ok = False

    if not ok:
        send_line(conn, "ERROR SENDFILE aborted (connection error)")
        return

    if dst:
        send_line(conn, "OK SENDFILE delivered to %s" % target_id)
    else:
        send_line(conn, "ERROR SENDFILE target offline or send failed (data discarded)")

# -------- Client thread ----------
def handle_client(conn, addr):
    client_id = None
    try:
        log("[ACCEPTED] %r" % (addr,))
        send_line(conn, "HELLO Send your client_id then commands. Type HELP for help.")

        line = recv_line(conn, timeout=15)
        if line is None:
            log("[WARN] no client_id from %r" % (addr,))
            return
        client_id = line.strip()
        if not client_id:
            log("[WARN] empty client_id from %r" % (addr,))
            return

        add_client(client_id, conn)
        log("[NEW] %s from %r" % (client_id, addr))
        send_line(conn, "OK Welcome %s" % client_id)

        while not stop_event.is_set():
            line = recv_line(conn)
            if line is None:
                break
            data = line.strip()
            if not data:
                continue

            # Split once to keep the raw tail intact
            cmd, raw_args = (data.split(' ', 1) + [''])[:2]
            cmd = cmd.upper()

            if cmd == "HELP":
                send_line(conn, "Commands: LIST | HELP | MSG <id> <msg> | BROADCAST <msg> | JOIN <group> | GROUP <group> <msg> | SENDFILE <id> <filename> <size> | EXIT")
            elif cmd == "LIST":
                send_line(conn, "Connected: " + list_clients_str())
            elif cmd == "MSG":
                if not raw_args or ' ' not in raw_args:
                    send_line(conn, "ERROR Usage: MSG <id> <message>")
                else:
                    target, msg = raw_args.split(' ', 1)
                    send_private(target, "%s (private): %s" % (client_id, msg))
            elif cmd == "BROADCAST":
                if not raw_args:
                    send_line(conn, "ERROR Usage: BROADCAST <message>")
                else:
                    send_broadcast(client_id, "%s (broadcast): %s" % (client_id, raw_args))
            elif cmd == "JOIN":
                if not raw_args:
                    send_line(conn, "ERROR Usage: JOIN <group>")
                else:
                    join_group(raw_args, client_id)
                    send_line(conn, "Joined group %s" % raw_args)
            elif cmd == "GROUP":
                if not raw_args or ' ' not in raw_args:
                    send_line(conn, "ERROR Usage: GROUP <group> <message>")
                else:
                    grp, msg = raw_args.split(' ', 1)
                    send_group(client_id, grp, "%s (group:%s): %s" % (client_id, grp, msg))
            elif cmd in ("SENDFILE", "FILE"):
                handle_sendfile(client_id, raw_args, conn)
            elif cmd in ("EXIT", "QUIT"):
                break
            else:
                send_line(conn, "ERROR Unknown command: %s" % data)

    except Exception as e:
        log("[ERROR] %r %s" % (addr, e))
    finally:
        try: conn.close()
        except: pass
        if client_id:
            remove_client(client_id, conn)
            log("[DISCONNECTED] %s" % client_id)
        else:
            log("[DISCONNECTED] %r" % (addr,))

# -------- Server console (admin) ----------
def console_loop():
    help_text = (
        "Server console commands:\n"
        "  HELP\n"
        "  LIST                      - list connected clients\n"
        "  GROUPS                    - list groups and members\n"
        "  MSG <id> <message>        - send private message from SERVER\n"
        "  BROADCAST <message>       - send message from SERVER to all\n"
        "  KICK <id>                 - disconnect a client\n"
        "  EXIT | QUIT | SHUTDOWN    - stop the server\n"
    )
    print help_text
    while not stop_event.is_set():
        try:
            line = raw_input("server> ")
        except (EOFError, KeyboardInterrupt):
            print "\n[ADMIN] Shutdown requested."
            stop_event.set()
            break

        if line is None:
            continue
        data = line.strip()
        if not data:
            continue

        cmd, raw_args = (data.split(' ', 1) + [''])[:2]
        U = cmd.upper()

        if U == "HELP":
            print help_text

        elif U == "LIST":
            ids = list_clients()
            if ids:
                print "[ADMIN] Connected (%d): %s" % (len(ids), ", ".join(ids))
            else:
                print "[ADMIN] No clients connected."

        elif U == "GROUPS":
            snap = list_groups_snapshot()
            if not snap:
                print "[ADMIN] No groups."
            else:
                print "[ADMIN] Groups:"
                for g, members in sorted(snap.items()):
                    print "   - %s: %s" % (g, ", ".join(members) if members else "(empty)")

        elif U == "MSG":
            if not raw_args or ' ' not in raw_args:
                print "[ADMIN] Usage: MSG <id> <message>"
            else:
                target, msg = raw_args.split(' ', 1)
                ok = send_private(target, "SERVER (admin): %s" % msg)
                if ok:
                    print "[ADMIN] Sent to %s" % target
                else:
                    print "[ADMIN] No such client: %s" % target

        elif U == "BROADCAST":
            if not raw_args:
                print "[ADMIN] Usage: BROADCAST <message>"
            else:
                send_broadcast("SERVER", "SERVER: %s" % raw_args)
                print "[ADMIN] Broadcast sent."

        elif U == "KICK":
            target = raw_args.strip()
            if not target:
                print "[ADMIN] Usage: KICK <id>"
            else:
                with lock:
                    conn = clients.get(target)
                if conn:
                    try:
                        send_line(conn, "INFO You were disconnected by server.")
                        conn.close()
                    except:
                        pass
                    # handle_client() will remove on finally; but ensure:
                    remove_client(target, conn)
                    print "[ADMIN] Kicked %s" % target
                else:
                    print "[ADMIN] No such client: %s" % target

        elif U in ("EXIT", "QUIT", "SHUTDOWN"):
            print "[ADMIN] Shutting down..."
            stop_event.set()
            break

        else:
            print "[ADMIN] Unknown command. Type HELP."

# -------- Main accept loop ----------
def main():
    print "=== BOOT ==="
    print "Python:", sys.version.split()[0]
    print "PID:", os.getpid()
    print "[LISTENING] %s:%s" % (HOST, PORT)

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(5)
    # non-blocking-ish accept loop using timeout so we can check stop_event
    server.settimeout(1.0)

    # Start admin console
    threading.Thread(target=console_loop).start()

    try:
        while not stop_event.is_set():
            try:
                conn, addr = server.accept()
            except socket.timeout:
                continue
            except Exception as e:
                if stop_event.is_set():
                    break
                log("[ACCEPT ERROR] %s" % e)
                continue

            t = threading.Thread(target=handle_client, args=(conn, addr))
            t.daemon = True
            t.start()

    finally:
        try: server.close()
        except: pass
        # Kick everyone on shutdown
        with lock:
            for cid, c in list(clients.items()):
                try: send_line(c, "INFO Server is shutting down.")
                except: pass
                try: c.close()
                except: pass
            clients.clear()
        print "[SHUTDOWN] Server stopped."

if __name__ == "__main__":
    main()
