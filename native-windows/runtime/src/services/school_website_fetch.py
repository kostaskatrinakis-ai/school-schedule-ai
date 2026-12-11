"""Bounded public HTTP downloads; redirects and DNS addresses are checked per hop."""
import ipaddress
import shutil
import socket
import subprocess
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

MAX_BYTES = 20 * 1024 * 1024


def public_target(url):
    parts = urlsplit(str(url).strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise ValueError("Χρειάζεται δημόσιος σύνδεσμος http ή https χωρίς στοιχεία σύνδεσης.")
    host = parts.hostname.encode("idna").decode("ascii")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port not in {80, 443}:
        raise ValueError("Ο σύνδεσμος πρέπει να χρησιμοποιεί δημόσια θύρα ιστού (80 ή 443).")
    addresses = {item[4][0] for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Η εισαγωγή συνδέσμου δέχεται μόνο δημόσιες ιστοσελίδες σχολείων.")
    address = sorted(addresses, key=lambda item: (":" in item, item))[0]
    netloc = ("[" + host + "]" if ":" in host else host) + (":" + str(port) if parts.port else "")
    clean = urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))
    return clean, host, port, address


def download(url, directory: Path, index: int):
    """Download a public school page with bounded redirects and pinned DNS."""
    curl = shutil.which("curl") or shutil.which("curl.exe")
    if not curl:
        raise ValueError("Δεν βρέθηκε curl/curl.exe για ασφαλή εισαγωγή ιστοσελίδας με pinned DNS.")
    body = directory / f"source-{index}"
    headers = directory / f"headers-{index}"
    for _ in range(5):
        url, host, port, address = public_target(url)
        resolved = "[" + address + "]" if ":" in address else address
        result = subprocess.run([
            curl, "--silent", "--show-error", "--noproxy", "*",
            "--proto", "=http,https", "--connect-timeout", "10", "--max-time", "30",
            "--max-filesize", str(MAX_BYTES), "--resolve", f"{host}:{port}:{resolved}",
            "--user-agent", "Mozilla/5.0 (compatible; SchoolScheduleAI/1.0)",
            "--dump-header", str(headers), "--output", str(body),
            "--write-out", "%{http_code}\n%{content_type}", "--url", url,
        ], capture_output=True, text=True, timeout=35, check=False)
        if result.returncode:
            raise ValueError("Η σελίδα δεν κατέβηκε ή υπερβαίνει τα 20 MB. Δοκίμασε τον άμεσο σύνδεσμο του προγράμματος.")
        status, _, content_type = result.stdout.partition("\n")
        if status in {"301", "302", "303", "307", "308"}:
            location = next((line.split(":", 1)[1].strip() for line in
                             headers.read_text(errors="replace").splitlines()[::-1]
                             if line.lower().startswith("location:")), "")
            if not location:
                break
            url = urljoin(url, location)
            continue
        if status != "200":
            raise ValueError(f"Η ιστοσελίδα επέστρεψε HTTP {status}. Χρειάζεται δημόσια προσβάσιμος σύνδεσμος.")
        if body.stat().st_size > MAX_BYTES:
            raise ValueError("Το αρχείο υπερβαίνει τα 20 MB.")
        return body, url, content_type.split(";", 1)[0].lower()
    raise ValueError("Η σελίδα έχει υπερβολικές ή μη έγκυρες ανακατευθύνσεις.")
