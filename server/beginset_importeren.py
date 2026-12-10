"""Importeer tijdelijk de Schauer-beginset zonder MQTT."""
import argparse
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import tempfile

from meetgegevens import open_opslag, overzicht, verwerk
from publiceren import json_tekst, lees_metingen, meettopic


DEELNEMER = "dummie_schauer"
ROL = "voederopname"
BRON = "schauer"
AANTAL = 146_649


def importeer(bronbestand, controlebestand, doelbestand):
    doelbestand = Path(doelbestand).resolve()
    if not doelbestand.is_file():
        raise FileNotFoundError("Start eerst de ontvanger uit notebook 05 om de verzameldatabase aan te maken.")

    controle = json.loads(Path(controlebestand).read_text(encoding="utf-8"))
    verwacht = controle["bronnen"]
    if (controle.get("deelnemerscode"), controle.get("rol")) != (DEELNEMER, ROL) or (
        set(verwacht) != {BRON} or verwacht[BRON]["aantal"] != AANTAL
    ):
        raise ValueError("Gebruik het broncontrolebestand van de volledige beginset van dummie_schauer.")

    topic = meettopic(DEELNEMER, ROL)
    with tempfile.TemporaryDirectory(prefix="iot-beginset-") as tijdelijk:
        staging = Path(tijdelijk) / "beginset.db"
        # Valideer buiten de verzameldatabase, zodat de ontvanger intussen kan blijven schrijven.
        with closing(open_opslag(staging)) as db, db:
            for bericht in lees_metingen(bronbestand, ROL, DEELNEMER, limiet=None):
                if verwerk(db, json_tekst(bericht), topic, DEELNEMER, ROL) != "nieuw":
                    raise ValueError("De aangeleverde werkdatabase bevat een ongeldig of dubbel meetrecord.")
        if overzicht(staging)["bronnen"] != verwacht:
            raise ValueError("De inhoud van de werkdatabase komt niet overeen met het broncontrolebestand.")

        doel_uri = doelbestand.as_uri() + "?mode=rw"
        with closing(sqlite3.connect(doel_uri, uri=True, timeout=30)) as db, db:
            db.execute("ATTACH DATABASE ? AS beginset", (staging.as_uri() + "?mode=ro",))
            db.execute("BEGIN IMMEDIATE")
            conflict = db.execute(
                """SELECT 1 FROM main.metingen AS aanwezig
                   JOIN beginset.metingen AS invoer USING (bron, record_id)
                   WHERE aanwezig.inhoud_sha256 != invoer.inhoud_sha256 LIMIT 1"""
            ).fetchone()
            if conflict:
                raise ValueError("Een bestaande Schauer-meting heeft andere inhoud; niets geïmporteerd.")
            nieuw = db.execute(
                """INSERT INTO main.metingen (
                       bron, record_id, meettype, dier_id, hok, datum, waarde, eenheid,
                       eerste_deelnemer, inhoud_json, inhoud_sha256, ontvangen_op
                   )
                   SELECT bron, record_id, meettype, dier_id, hok, datum, waarde, eenheid,
                          eerste_deelnemer, inhoud_json, inhoud_sha256, ontvangen_op
                   FROM beginset.metingen WHERE bron = ?
                   ON CONFLICT(bron, record_id) DO NOTHING""",
                (BRON,),
            ).rowcount
            totaal = db.execute("SELECT COUNT(*) FROM main.metingen WHERE bron = ?", (BRON,)).fetchone()[0]
    return nieuw, totaal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("/var/lib/iot/verzamelde_metingen.db"))
    args = parser.parse_args()
    map = Path(__file__).resolve().parent
    nieuw, totaal = importeer(map / "schauer.db", map / "partner_broncontrole.json", args.database)
    print(f"Schauer: {nieuw:,} nieuwe records, {totaal:,} in totaal. Aantal en SHA-256 van de beginset gecontroleerd.")
    if totaal != AANTAL:
        print("De verzameldatabase bevat ook extra Schauer-records. Die zijn behouden; stap 7 verwacht alleen de beginset.")


if __name__ == "__main__":
    main()
