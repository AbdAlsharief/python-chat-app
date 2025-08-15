# -*- coding: utf-8 -*-
# CLI chat client (Python 2.7) with SENDFILE and file receiving (spaces in names handled)
import socket
import threading
import sys
import os

HOST = "127.0.0.1"   # change to server IP if needed
PORT = 50333

def recv_line(sock):
    buf = []
    while True:
        ch = sock.recv(1)
        if not ch:
            return None
        if ch == '\n':
            break
        buf.append(ch)
    try:
        return (''.join(buf)).decode('utf-8', 'replace')
    except:
        return ''.join(buf)

def receive_messages(sock):
    downloads = os.path.join(os.getcwd(), "downloads")
    try:
        if not os.path.isdir(downloads):
            os.makedirs(downloads)
    except:
        pass

    while True:
        try:
            line = recv_line(sock)
            if line is None:
                break

            if line.startswith("FILEFROM "):
                # FILEFROM <sender> <filename> <size>
                # Use rsplit so filenames with spaces work.
                head = line[len("FILEFROM "):]
                if ' ' not in head:
                    sys.stdout.write("\nCLIENT: bad FILEFROM header\n> "); sys.stdout.flush(); continue
                # Split sender
                sender, rest = (head.split(' ', 1) + [''])[:2]
                if ' ' not in rest:
                    sys.stdout.write("\nCLIENT: bad FILEFROM header\n> "); sys.stdout.flush(); continue
                # From the END: filename (with spaces) and size
                filename_part, size_s = rest.rsplit(' ', 1)
                filename = filename_part.strip()
                try:
                    size = int(size_s)
                except:
                    sys.stdout.write("\nCLIENT: bad size in FILEFROM\n> "); sys.stdout.flush(); continue

                remain = size
                chunks = []
                ok = True
                try:
                    while remain > 0:
                        chunk = sock.recv(min(4096, remain))
                        if not chunk:
                            ok = False
                            break
                        chunks.append(chunk)
                        remain -= len(chunk)
                except:
                    ok = False

                if not ok:
                    sys.stdout.write("\nCLIENT: file transfer interrupted\n> "); sys.stdout.flush(); continue

                # Save (defang risky executables slightly)
                safe_name = filename.replace("/", "_").replace("\\", "_")
                danger = (".bat", ".cmd", ".vbs", ".js", ".ps1", ".exe", ".com", ".scr", ".hta")
                if safe_name.lower().endswith(danger):
                    safe_name += ".safe"

                path = os.path.join(downloads, safe_name)
                try:
                    with open(path, "wb") as f:
                        f.write(''.join(chunks))
                    # Print just the name to avoid clickable full paths in IDEs
                    sys.stdout.write("\nReceived file from %s -> %s (%d bytes) [saved in 'downloads']\n> " %
                                     (sender, safe_name, size))
                    sys.stdout.flush()
                except Exception as e:
                    sys.stdout.write("\nCLIENT: failed to save file: %s\n> " % e)
                    sys.stdout.flush()
            else:
                sys.stdout.write("\n" + line + "\n> ")
                sys.stdout.flush()
        except:
            break

def sendfile(sock, target_id, path):
    if not os.path.isfile(path):
        print "CLIENT: file not found:", path
        return
    size = os.path.getsize(path)
    name = os.path.basename(path)
    header = "SENDFILE %s %s %d\n" % (target_id, name, size)
    try:
        sock.sendall(header.encode('utf-8'))
    except:
        sock.sendall(header)
    with open(path, "rb") as f:
        while True:
            chunk = f.read(4096)
            if not chunk:
                break
            sock.sendall(chunk)
    print "CLIENT: file sent request -> %s (%d bytes)" % (target_id, size)

def main():
    try:
        client_id = raw_input("Enter your ID: ").strip()
    except KeyboardInterrupt:
        return
    if not client_id:
        print "ID cannot be empty."
        return

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.connect((HOST, PORT))
    except Exception as e:
        print "Failed to connect: {}".format(e)
        return

    try:
        sock.sendall(client_id + "\n")
    except:
        print "Error sending ID"
        return

    t = threading.Thread(target=receive_messages, args=(sock,))
    t.daemon = True
    t.start()

    print "Commands:"
    print "  HELP"
    print "  LIST"
    print "  MSG <id> <msg>"
    print "  BROADCAST <msg>"
    print "  JOIN <group>"
    print "  GROUP <group> <msg>"
    print "  SENDFILE <id> <path>"
    print "  EXIT (or QUIT)"

    try:
        while True:
            try:
                line = raw_input("> ")
            except (EOFError, KeyboardInterrupt):
                print ""
                break

            line = line.strip()
            if not line:
                continue

            upper = line.upper()
            if upper in ("EXIT", "QUIT"):
                try:
                    sock.sendall("EXIT\n")
                except:
                    pass
                break

            if upper.startswith("SENDFILE "):
                parts = line.split(" ", 2)  # SENDFILE <id> <path>
                if len(parts) < 3:
                    print "CLIENT: Usage: SENDFILE <id> <path>"
                    continue
                target_id, path = parts[1], parts[2]
                sendfile(sock, target_id, path)
                continue

            try:
                sock.sendall(line + "\n")
            except:
                print "Connection closed."
                break

    finally:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except:
            pass
        try:
            sock.close()
        except:
            pass

if __name__ == "__main__":
    main()
