"""Esporta l'arte di Jenny (riposo + volo Pegman) come webp per la WebUI.

Sorgenti: canvas QUADRATI 3000x3000 in questa cartella, disegnati
dall'artista gia' alla scala giusta e coerenti tra loro (personaggio della
stessa dimensione, teste allineate sul canvas). Qui NON si scala, NON si
ritaglia e NON si normalizza nulla: ogni webp e' il quadrato intero,
solo ridotto a SIZE x SIZE con lo stesso fattore per tutti (la scala
relativa tra le pose non viene mai toccata).

A runtime il layer di volo coincide esattamente col box del duo (tutte le
img sono width:100% del quadrato): l'unica costante calcolata qui a build
time e' il pivot della posa appesa — la punta della manica alzata (la
"mano"), misurata a mano sul canvas di jenny-hang.png perche' la sagoma
li' attorno e' ambigua (le ciocche superano la manica in altezza).

Output in jenny/templates/ui/assets/: jenny-{side,side-talk,hang,fall,
ground,walk1,walk2,hello1,hello2,idle}.webp, tutti SIZE x SIZE.

Il pensa e i quattro frame del parlato non si esportano piu': quello stato
adesso e' a due livelli (v. LAYERS sotto), e un webp che nessuno mostra
marcirebbe. I sorgenti restano in cartella: sono il riferimento con cui il
test della registrazione verifica che corpo + faccia ricompongano l'originale
(tests/webui/test_mascot_layer_sources.py). Nei sorgenti talk_* il numero
indica la bocca (1=aperta, 2=chiusa) e la lettera la posa (a=mano alzata,
b=braccia giu').

**Una variante per posa.** Fino al 08/09/2026 ogni posa esisteva in due
copie, line-art bianco/nero e colore, e il client rimappava il suffisso
-color su una preferenza dell'utente. La preferenza e' stata ritirata:
resta il colore, col nome piano.

**Due tabelle.** ``FILES`` sono le pose "cotte", con la faccia disegnata
dentro: le usano il docked, il volo e l'onboarding. ``LAYERS`` sono i
sorgenti a due livelli — corpi senza faccia e facce da sola — che la
companion sovrappone a mascotte intera.
Sono lo stesso canvas e lo stesso export: la composizione e' a runtime,
due <img> impilate, e qui non si compone niente.

**I costumi** (dal 12/12/2026, v. ``COSTUMES``) sono l'unica eccezione: un
costume porta solo i **corpi** — Jennilla e' Jenny col pigiama da dinosauro,
disegnata sopra le sue pose, stessa testa nello stesso punto del quadrato — e
le facce restano quelle di Jenny. Le pose cotte che il costume non ha (al bordo,
il saluto, il riposo dell'onboarding) qui si **compongono**: corpo del costume
+ faccia di Jenny, un incollaggio e nient'altro. Il canvas di un costume e'
un quadrato di qualunque lato: le posizioni sono frazioni, e l'export lo porta
comunque a SIZE.
"""
from pathlib import Path

from PIL import Image

SRC = Path(__file__).resolve().parent
OUT = SRC.parent.parent / "jenny" / "templates" / "ui" / "assets"
SIZE = 768
QUALITY = 80

# Punta della manica alzata (la mano) sul canvas 3000x3000 di jenny-hang.png.
HAND_PIVOT = (1525, 1300)

FILES = [
    ("side", "jenny-side.PNG"),
    ("hang", "jenny-hang.PNG"),
    ("fall", "jenny-fall.PNG"),
    ("ground", "jenny-ground.PNG"),
    ("walk1", "jenny-walk1.PNG"),
    ("walk2", "jenny-walk2.PNG"),
    ("hello1", "hello1.PNG"),
    ("hello2", "hello2.PNG"),
    ("idle", "idle.PNG"),
    ("side-talk", "jenny-side-talk.PNG"),
]

# Sorgenti a due livelli, esportati come jenny-<stem con i trattini>.webp.
# Nome del file = cosa e': ``face_front_happy`` e' la faccia di **riposo**
# dell'espressione (per happy e' un sorriso a bocca aperta, ed e' giusto),
# ``_talk`` e' l'altra bocca. All'animatore del parlato serve la coppia, e
# l'ordine non si vede.
#
# Dal 28/09/2026 anche l'orientamento ``side`` per gli umori: al bordo, con
# un umore vivo, il corpo di lato senza faccia e la faccia dell'umore sopra.
#
# In cartella ci sono altri 10 sorgenti a livelli che qui NON si esportano:
# le bocche alternative degli umori, davanti e di lato (il parlato espressivo
# non c'e' ancora), la faccia di lato che pensa, il corpo di lato col gesto
# e i corpi del saluto. Un webp che nessuno puo' mostrare non va nel manifest
# e marcirebbe: quando servira', si aggiunge la riga qui.
LAYERS = [
    "body_front_idle",
    "body_front_hand",
    "body_front_think",
    "face_front_normal",
    "face_front_normal_talk",
    "face_front_thinking",
    "face_front_happy",
    "face_front_sad",
    "face_front_angry",
    "body_side_idle",
    "face_side_happy",
    "face_side_sad",
    "face_side_angry",
]


# ── Costumi ──
# Un costume e' una cartella in ``costumes/<id>/`` coi corpi chiamati come quelli
# di Jenny. ``COSTUME_POSES`` dice cosa si esporta e da che cosa: un sorgente
# del costume da solo, oppure un corpo del costume con sopra una faccia di Jenny.
#
# **Ogni corpo vuole le facce del suo orientamento.** I corpi ``front`` del
# riposo, del gesto e del pensa guardano dritti; quelli del saluto
# (``body_front_wave*``, il nome e' quello di Jenny) e quelli di lato hanno la
# testa in diagonale, e prendono la faccia di lato. Con la faccia dritta gli
# occhi del saluto venivano storti: misurato e corretto il 12/12/2026.
#
# La faccia di lato **neutra** non esiste come file (``README.md``, *Due
# livelli*): si ricava dalla posa cotta togliendo il corpo, v. ``_side_face``.
# Lo spostamento, in frazioni del quadrato, e' quello della testa del corpo del
# saluto rispetto al corpo di lato, misurato sui capelli: 0 per gli altri.
COSTUME_POSES = {
    "body-front-idle": ("body_front_idle", None, (0, 0)),
    "body-front-hand": ("body_front_hand", None, (0, 0)),
    "body-front-think": ("body_front_think", None, (0, 0)),
    "body-side-idle": ("body_side_idle", None, (0, 0)),
    "side": ("body_side_idle", "side:jenny-side", (0, 0)),
    "side-talk": ("body_side_idle", "side:jenny-side-talk", (0, 0)),
    "idle": ("body_front_idle", "face_front_normal", (0, 0)),
    "hello1": ("body_front_wave1", "side:jenny-side-talk", (0.003, 0.005)),
    "hello2": ("body_front_wave2", "side:jenny-side-talk", (0.003, 0.004)),
    "hang": ("jenny-hang", None, (0, 0)),
    "fall": ("jenny-fall", None, (0, 0)),
    "ground": ("jenny-ground", None, (0, 0)),
    "walk1": ("jenny-walk1", None, (0, 0)),
    "walk2": ("jenny-walk2", None, (0, 0)),
}
COSTUMES = ["jennilla"]

# Sotto questo scarto (su 255, per canale) un pixel della posa cotta e' ancora
# il corpo: sopra e' la faccia. 28 tiene dentro l'antialias del contorno.
FACE_DELTA = 28


def _export(src_png: Path, dest: Path) -> None:
    """Ridimensiona un sorgente 3000x3000 a SIZE x SIZE e salva in webp."""
    im = Image.open(src_png).convert("RGBA")
    assert im.size == (3000, 3000), f"{src_png.name}: atteso canvas 3000x3000, trovato {im.size}"
    im.resize((SIZE, SIZE), Image.LANCZOS).save(dest, "WEBP", quality=QUALITY)
    print(f"{dest.name}: {dest.stat().st_size // 1024} KB")


def _side_face(cooked: str) -> Image.Image:
    """La faccia di lato di una posa cotta: i pixel in cui differisce da ``body_side_idle``."""
    pose = Image.open(SRC / f"{cooked}.PNG").convert("RGBA")
    body = Image.open(SRC / "body_side_idle.PNG").convert("RGBA")
    out = Image.new("RGBA", pose.size, (0, 0, 0, 0))
    pp, bp, op = pose.load(), body.load(), out.load()
    for y in range(pose.height):
        for x in range(pose.width):
            p = pp[x, y]
            if not p[3]:
                continue
            b = bp[x, y]
            if max(abs(p[0] - b[0]), abs(p[1] - b[1]), abs(p[2] - b[2])) > FACE_DELTA or abs(p[3] - b[3]) > 40:
                op[x, y] = p
    return out


def _face(name: str, side: int, cache: dict) -> Image.Image:
    """Una faccia di Jenny portata sul lato del canvas del costume."""
    if (name, side) not in cache:
        face = _side_face(name[5:]) if name.startswith("side:") else Image.open(SRC / f"{name}.PNG").convert("RGBA")
        cache[(name, side)] = face.resize((side, side), Image.LANCZOS)
    return cache[(name, side)]


def export_costume(costume: str) -> None:
    folder = SRC / "costumes" / costume
    dest = OUT / "costumes" / costume
    dest.mkdir(parents=True, exist_ok=True)
    faces: dict = {}
    for pose, (body, face, (dx, dy)) in COSTUME_POSES.items():
        im = Image.open(folder / f"{body}.PNG").convert("RGBA")
        assert im.width == im.height, f"{costume}/{body}: il canvas deve essere quadrato, e' {im.size}"
        if face:
            layer = _face(face, im.width, faces)
            im.alpha_composite(layer, (round(dx * im.width), round(dy * im.height)))
        target = dest / f"jenny-{pose}.webp"
        im.resize((SIZE, SIZE), Image.LANCZOS).save(target, "WEBP", quality=QUALITY)
        print(f"costumes/{costume}/{target.name}: {target.stat().st_size // 1024} KB")


def export_jenny() -> None:
    for name, png in FILES:
        _export(SRC / png, OUT / f"jenny-{name}.webp")
    for stem in LAYERS:
        _export(SRC / f"{stem}.PNG", OUT / f"jenny-{stem.replace('_', '-')}.webp")

    print(f"PIVOT_X = {HAND_PIVOT[0] / 3000:.4f}; PIVOT_Y = {HAND_PIVOT[1] / 3000:.4f}")


if __name__ == "__main__":
    # Senza argomenti tutto; ``jenny`` o il nome di un costume per una parte sola.
    import sys

    wanted = sys.argv[1:] or ["jenny", *COSTUMES]
    for what in wanted:
        if what == "jenny":
            export_jenny()
        else:
            assert what in COSTUMES, f"costume sconosciuto: {what}"
            export_costume(what)
