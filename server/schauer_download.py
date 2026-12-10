"""Stel tijdelijk één Schauer-pakket beschikbaar via de bestaande HTTPS-site."""
import argparse
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile


SITE = Path("/etc/nginx/sites-available/practicum")
SNIPPET = Path("/etc/nginx/snippets/iot-schauer-download.conf")
DATAMAP = Path("/var/www/iot-schauer")
INCLUDE = f"    include {SNIPPET};\n"
ROUTE = "/iot-schauer/"


def schrijf(pad, inhoud):
    with tempfile.NamedTemporaryFile(dir=pad.parent, delete=False) as bestand:
        tijdelijk = Path(bestand.name)
    try:
        tijdelijk.write_text(inhoud, encoding="utf-8")
        tijdelijk.chmod(pad.stat().st_mode & 0o777 if pad.exists() else 0o644)
        tijdelijk.replace(pad)
    finally:
        tijdelijk.unlink(missing_ok=True)


def herstel(pad, inhoud):
    if inhoud is None:
        pad.unlink(missing_ok=True)
    else:
        schrijf(pad, inhoud)


def herlaad():
    subprocess.run(["nginx", "-t"], check=True)
    subprocess.run(["systemctl", "reload", "nginx"], check=True)


def instellen(pakket):
    sitepad = SITE.resolve()
    site = sitepad.read_text(encoding="utf-8")
    vorige_snippet = SNIPPET.read_text(encoding="utf-8") if SNIPPET.exists() else None
    oude_code = re.search(r"location = " + ROUTE + r"([0-9a-f]{48}) \{", vorige_snippet or "")

    nieuw_bestand = None
    code = None
    if pakket is None:
        if INCLUDE not in site:
            return None
        nieuwe_site = site.replace(INCLUDE, "", 1)
    else:
        if not pakket.is_file() or pakket.stat().st_size == 0:
            raise FileNotFoundError(f"Pakket ontbreekt of is leeg: {pakket}")
        if INCLUDE in site:
            nieuwe_site = site
        else:
            anker = re.compile(r"^[ \t]*location[ \t]+/[ \t]*\{[ \t]*$", re.MULTILINE)
            matches = list(anker.finditer(site))
            if len(matches) != 1:
                raise ValueError(f"{SITE} bevat niet precies één gebruikelijk 'location /'-blok.")
            positie = matches[0].start()
            nieuwe_site = site[:positie] + INCLUDE + site[positie:]
        DATAMAP.mkdir(mode=0o755, exist_ok=True)
        code = secrets.token_hex(24)
        nieuw_bestand = DATAMAP / f"{code}.tar.gz"

    try:
        if nieuw_bestand is not None:
            shutil.copyfile(pakket, nieuw_bestand)
            nieuw_bestand.chmod(0o644)
            schrijf(SNIPPET, (
                f"location = {ROUTE}{code} {{\n"
                f"    alias {nieuw_bestand};\n"
                "    limit_except GET { deny all; }\n"
                "    access_log off;\n"
                "    default_type application/gzip;\n"
                '    add_header Cache-Control "private, no-store" always;\n'
                '    add_header Content-Disposition \'attachment; filename="05_dummie_schauer.tar.gz"\';\n'
                "}\n"
            ))
        if nieuwe_site != site:
            schrijf(sitepad, nieuwe_site)
        herlaad()
    except Exception:
        herstel(sitepad, site)
        herstel(SNIPPET, vorige_snippet)
        if nieuw_bestand is not None:
            nieuw_bestand.unlink(missing_ok=True)
        raise

    if oude_code:
        (DATAMAP / f"{oude_code[1]}.tar.gz").unlink(missing_ok=True)
    if pakket is None:
        SNIPPET.unlink(missing_ok=True)
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actie = parser.add_mutually_exclusive_group(required=True)
    actie.add_argument("--pakket", type=Path)
    actie.add_argument("--uit", action="store_true")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.exit(1, "Voer dit script met sudo uit op de dummie-Droplet.\n")
    code = instellen(args.pakket)
    if code:
        print(f"Deel deze link alleen met de studenten: https://159.89.142.230{ROUTE}{code}")
    else:
        print("De Schauer-download staat uit.")


if __name__ == "__main__":
    main()
