#!/usr/bin/env python3
"""Cadran de bureau : heure, météo et tâches du jour, dessinés directement à l'écran.

  cadran.py              lance l'affichage (fait par le service)
  cadran.py --connexion  demande le mot de passe du Kanban et garde la session
  cadran.py --image F    dessine une image de l'écran dans le fichier F
"""
import argparse, configparser, fcntl, getpass, json, os, struct, sys, threading, time, unicodedata
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

ICI = Path(__file__).resolve().parent
REGLAGES = Path(os.environ.get('CADRAN_REGLAGES', '/etc/cadran/reglages.ini'))
SESSION = Path(os.environ.get('CADRAN_SESSION', '/var/lib/cadran/session'))
L, H = 480, 320
MAX_TACHES = 6

JOURS = ['Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche']
MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juill.', 'août', 'sept.', 'oct.', 'nov.', 'déc.']

COULEURS = {
    'jour': dict(gauche='#0f3d44', gauche_texte='#f3f8f7', gauche_doux='#bcd6d5', droite='#f4ecdf',
                 texte='#2a2a2c', doux='#685d4c', ligne='#dacdb8', point='#0f3d44'),
    'soir': dict(gauche='#13262a', gauche_texte='#ffd48a', gauche_doux='#b3a78f', droite='#0b1517',
                 texte='#e8dfd0', doux='#a89d88', ligne='#26383b', point='#ffd48a'),
}

# Codes météo de l'OMM, tels que renvoyés par Open-Meteo : (texte, icône)
METEO = {
    0: ('Dégagé', 'soleil'), 1: ('Plutôt dégagé', 'eclaircies'), 2: ('Partiellement nuageux', 'eclaircies'), 3: ('Nuageux', 'nuage'),
    45: ('Brouillard', 'brouillard'), 48: ('Brouillard givrant', 'brouillard'),
    51: ('Bruine légère', 'bruine'), 53: ('Bruine', 'bruine'), 55: ('Bruine forte', 'bruine'),
    56: ('Bruine verglaçante', 'verglas'), 57: ('Bruine verglaçante', 'verglas'),
    61: ('Pluie légère', 'pluie'), 63: ('Pluie', 'pluie'), 65: ('Forte pluie', 'pluie'),
    66: ('Pluie verglaçante', 'verglas'), 67: ('Pluie verglaçante', 'verglas'),
    71: ('Neige légère', 'neige'), 73: ('Neige', 'neige'), 75: ('Forte neige', 'neige'), 77: ('Neige en grains', 'neige'),
    80: ('Averses légères', 'pluie'), 81: ('Averses', 'pluie'), 82: ('Fortes averses', 'pluie'),
    85: ('Averses de neige', 'neige'), 86: ('Averses de neige', 'neige'),
    95: ('Orage', 'orage'), 96: ('Orage et grêle', 'orage'), 99: ('Orage et grêle', 'orage'),
}


def dire(*mots):
    print(*mots, flush=True)


# ---------- Réglages ----------
class Reglages:
    def __init__(self):
        c = configparser.ConfigParser(interpolation=None)
        c.read(REGLAGES, encoding='utf-8')
        self.kanban = c.get('kanban', 'adresse', fallback='').strip().rstrip('/')
        self.latitude = c.getfloat('meteo', 'latitude', fallback=45.5088)
        self.longitude = c.getfloat('meteo', 'longitude', fallback=-73.5878)
        self.soir = plage(c.get('affichage', 'soir', fallback='18:00-08:00'))
        self.attenue = plage(c.get('affichage', 'attenue', fallback='00:00-07:00'))
        self.luminosite = min(100, max(10, c.getint('affichage', 'luminosite', fallback=50)))
        self.noir = plage(c.get('affichage', 'noir', fallback=''))


def plage(texte):
    """'18:00-08:00' -> (1080, 480) en minutes; vide -> None."""
    if not texte.strip():
        return None
    try:
        debut, fin = ((int(h) * 60 + int(m)) for h, m in (x.strip().split(':') for x in texte.split('-')))
    except ValueError:
        sys.exit(f'Réglage illisible : « {texte} ». Format attendu : 18:00-08:00')
    return debut, fin


def dans(p, quand):
    if not p:
        return False
    m, (debut, fin) = quand.hour * 60 + quand.minute, p
    return debut <= m < fin if debut <= fin else m >= debut or m < fin


# ---------- Kanban ----------
class SessionExpiree(Exception):
    pass


class SansRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


ouvrir = urllib.request.build_opener(SansRedirection, urllib.request.ProxyHandler({})).open


def connexion(adresse, mot_de_passe):
    """Ouvre une session et renvoie son jeton. Le mot de passe n'est gardé nulle part."""
    r = urllib.request.Request(adresse + '/api/login', json.dumps({'password': mot_de_passe}).encode(),
                               {'content-type': 'application/json', 'x-kanban': '1'})
    with ouvrir(r, timeout=20) as rep:
        for c in rep.headers.get_all('set-cookie') or []:
            if c.startswith('kanban='):
                return c[7:].split(';')[0]
    raise ValueError("Cette adresse ne mène pas au Kanban.")


def lire_taches(adresse):
    """Même route que le widget Android. Renvoie {'date', 'prevues', 'reste', 'fetes'}."""
    try:
        jeton = SESSION.read_text().strip()
    except OSError:
        raise SessionExpiree
    r = urllib.request.Request(adresse + '/api/today', headers={'cookie': 'kanban=' + jeton, 'x-kanban': '1'})
    try:
        with ouvrir(r, timeout=15) as rep:
            jour = json.load(rep)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise SessionExpiree
        raise
    # Le Kanban crée les cartes d'anniversaire avec un identifiant « t_an_… » : ce ne sont pas des tâches à compter.
    fetes, cartes = [], []
    for c in jour['cards']:
        (fetes if str(c['id']).startswith('t_an_') else cartes).append(c)
    noms = lambda l: [str(c['n']) for c in l if not c['done']]
    return {'date': jour['date'], 'prevues': len(cartes), 'reste': noms(cartes), 'fetes': noms(fetes)}


# ---------- Météo ----------
def lire_meteo(reg):
    q = urllib.parse.urlencode({
        'latitude': reg.latitude, 'longitude': reg.longitude, 'current': 'temperature_2m,weather_code,is_day',
        'daily': 'temperature_2m_max,temperature_2m_min', 'timezone': 'auto', 'forecast_days': 1})
    with urllib.request.urlopen('https://api.open-meteo.com/v1/forecast?' + q, timeout=30) as rep:
        d = json.load(rep)
    return {'temp': d['current']['temperature_2m'], 'code': int(d['current']['weather_code']), 'clair': bool(d['current']['is_day']),
            'max': d['daily']['temperature_2m_max'][0], 'min': d['daily']['temperature_2m_min'][0]}


# ---------- Lecture en arrière-plan ----------
class Donnees:
    """Garde en mémoire la dernière réponse valide : rien n'est écrit sur la carte SD."""

    def __init__(self, reg):
        self.reg, self.taches, self.meteo = reg, None, None
        self.taches_a = self.meteo_a = 0.0
        self.expiree = False
        self.change = threading.Event()

    def demarrer(self):
        threading.Thread(target=self._boucle, args=('Kanban', self._taches, 60, 30), daemon=True).start()
        threading.Thread(target=self._boucle, args=('Météo', self._meteo, 1200, 60), daemon=True).start()

    def _taches(self):
        try:
            self.taches = lire_taches(self.reg.kanban)
        except SessionExpiree:
            self.expiree = True
            raise
        self.taches_a, self.expiree = time.monotonic(), False

    def _meteo(self):
        self.meteo = lire_meteo(self.reg)
        self.meteo_a = time.monotonic()

    def _boucle(self, nom, lire, pause, reessai):
        erreur = None
        while True:
            try:
                lire()
                if erreur is not None:
                    dire(f'{nom} : de retour.')
                erreur, attente = None, pause
            except Exception as e:
                texte = 'session expirée, lancez cadran-connexion' if isinstance(e, SessionExpiree) else f'{type(e).__name__} {e}'
                if texte != erreur:
                    dire(f'{nom} : {texte}')
                erreur, attente = texte, reessai
            self.change.set()
            time.sleep(attente)

    def etat(self, maintenant):
        """Ce qu'il faut dessiner, comparé d'un tour à l'autre pour ne redessiner qu'au besoin."""
        t = self.taches
        # Une liste d'hier ne doit pas passer pour celle d'aujourd'hui.
        if t and t['date'] != maintenant.strftime('%Y-%m-%d'):
            t = None
        coupe = t is not None and time.monotonic() - self.taches_a > 600
        m = self.meteo if self.meteo and time.monotonic() - self.meteo_a < 3 * 3600 else None
        return {'taches': t, 'coupe': coupe, 'expiree': self.expiree, 'jamais': not self.taches_a, 'meteo': m}


# ---------- Dessin ----------
POLICES = {}
LISIBLES = set((ICI / 'polices/caracteres.txt').read_text(encoding='utf-8'))


def police(nom, taille):
    if (nom, taille) not in POLICES:
        POLICES[nom, taille] = ImageFont.truetype(str(ICI / f'polices/{nom}.ttf'), taille)
    return POLICES[nom, taille]


METRIQUES = {'texte': (1.0, 0.26), 'texte-gras': (1.0, 0.26), 'titre': (0.944, 0.256), 'heure': (0.944, 0.256)}


def base(nom, taille, haut, interligne):
    """Ligne de base d'un texte placé comme dans la maquette (CSS)."""
    a, d = METRIQUES[nom]
    return round(haut + (interligne - (a + d) * taille) / 2 + a * taille)


def ecrire(d, x, haut, interligne, texte, nom, taille, couleur, ancre='l'):
    d.text((x, base(nom, taille, haut, interligne)), texte, font=police(nom, taille), fill=couleur, anchor=ancre + 's')


def largeur(texte, nom, taille, espace):
    f = police(nom, taille)
    return sum(f.getlength(c) + espace for c in texte)


def ecrire_serre(d, x, haut, interligne, texte, nom, taille, couleur, espace):
    f, y = police(nom, taille), base(nom, taille, haut, interligne)
    for c in texte:
        d.text((round(x), y), c, font=f, fill=couleur, anchor='ls')
        x += f.getlength(c) + espace


def nettoyer(texte):
    """Retire ce que la police ne sait pas écrire (émojis); garde la lettre de base si possible."""
    r = ''
    for c in unicodedata.normalize('NFC', texte):
        r += c if c in LISIBLES else ''.join(b for b in unicodedata.normalize('NFKD', c) if b in LISIBLES)
    return ' '.join(r.split()) or 'Sans nom'


def couper(texte, taille, maxi, nom='texte'):
    f = police(nom, taille)
    if f.getlength(texte) <= maxi:
        return texte
    while texte and f.getlength(texte.rstrip() + '…') > maxi:
        texte = texte[:-1]
    return texte.rstrip() + '…'


def degres(v):
    v = round(v)
    return f'{"−" if v < 0 else ""}{abs(v)}°'


def coller(img, nom, x, y):
    i = Image.open(ICI / f'assets/{nom}.png').convert('RGBA')
    img.paste(i, (x, y), i)


def attenuer(img, pourcent):
    """Assombrit l'image : le rétroéclairage de l'écran ne se commande pas depuis le Pi."""
    return img if pourcent >= 100 else img.point(lambda v: v * pourcent // 100)


def phrase_du_jour(jour):
    """Une phrase par jour, la même jusqu'à minuit ; toutes passent avant qu'une revienne."""
    lignes = (ICI / 'phrases.txt').read_text(encoding='utf-8').splitlines()
    phrases = [l.strip() for l in lignes if l.strip() and not l.startswith('#')] or ['Tout est fait']
    return phrases[jour.toordinal() * 7 % len(phrases) if len(phrases) % 7 else jour.toordinal() % len(phrases)]


def en_lignes(texte, f, maxi):
    """Coupe en lignes de longueurs proches, ou None si un mot dépasse."""
    def couper_a(l):
        lignes = ['']
        for mot in texte.split(' '):
            essai = f'{lignes[-1]} {mot}'.strip()
            if f.getlength(essai) <= l:
                lignes[-1] = essai
            elif f.getlength(mot) > l:
                return None
            else:
                lignes.append(mot)
        return lignes
    large = couper_a(maxi)
    if large:
        for l in range(60, maxi, 4):
            serre = couper_a(l)
            if serre and len(serre) == len(large):
                return serre
    return large


def ecrire_phrase(d, texte, haut, bas, couleur):
    for taille in (26, 24, 22, 20, 18):
        lignes, inter = en_lignes(texte, police('titre', taille), 212), round(taille * 1.25)
        if lignes and len(lignes) * inter <= bas - haut:
            break
    y = haut + (bas - haut - len(lignes or [texte]) * inter) // 2
    for i, l in enumerate(lignes or [texte]):
        ecrire(d, 344, y + i * inter, inter, l, 'titre', taille, couleur, 'm')


def dessiner(maintenant, mode, etat, heure_sure=True):
    c = COULEURS[mode]
    img = Image.new('RGB', (L, H), c['droite'])
    d = ImageDraw.Draw(img)

    # À gauche : heure, date et météo, centrées.
    d.rectangle((0, 0, 217, H), fill=c['gauche'])
    centre = 114
    heure = maintenant.strftime('%H:%M') if heure_sure else '––:––'
    ecrire_serre(d, centre - largeur(heure, 'heure', 68, -2) / 2, 26, 76, heure, 'heure', 68, c['gauche_texte'], -2)
    if heure_sure:
        n = '1er' if maintenant.day == 1 else maintenant.day
        ecrire(d, centre, 108, 24, f'{JOURS[maintenant.weekday()]} {n} {MOIS[maintenant.month - 1]}', 'texte', 18, c['gauche_doux'], 'm')
    m = etat['meteo']
    if m:
        texte, icone = METEO.get(m['code'], ('', 'nuage'))
        if not m['clair']:
            icone = {'soleil': 'lune', 'eclaircies': 'eclaircies_nuit'}.get(icone, icone)
        temp = degres(m['temp'])
        x = centre - (58 + 12 + largeur(temp, 'titre', 50, -1)) / 2
        coller(img, f'{icone}-{mode}', round(x), 180)
        ecrire_serre(d, x + 70, 182, 54, temp, 'titre', 50, c['gauche_texte'], -1)
        taille = 19
        while police('texte', taille).getlength(texte) > 184:
            taille -= 1
        ecrire(d, centre, 246, 24, texte, 'texte', taille, c['gauche_texte'], 'm')
        ecrire(d, centre, 270, 22, f'Max {degres(m["max"])} · Min {degres(m["min"])}', 'texte', 16, c['gauche_doux'], 'm')

    # À droite : ce qui reste à faire.
    t = etat['taches']
    if t and not t['reste'] and not t['fetes']:
        coller(img, f'coche-{mode}', 312, 34)
        ecrire_phrase(d, phrase_du_jour(maintenant) if t['prevues'] else 'Rien de prévu', 108, 232, c['texte'])
        coller(img, f'perso-{mode}', 290, 240)
        return img
    ecrire(d, 236, 26, 28, 'Aujourd’hui', 'titre', 21, c['texte'])
    if not t:
        d.line((236, 60, 451, 60), fill=c['ligne'])
        if etat['expiree']:
            lignes = ['Connexion à refaire', 'cadran-connexion']
        elif etat['jamais'] and etat.get('debut'):
            lignes = ['Chargement…']
        else:
            lignes = ['Kanban injoignable']
        for i, l in enumerate(lignes):
            ecrire(d, 236, 68 + 26 * i, 24, l, 'texte', 18 if i == 0 else 16, c['doux'])
        return img
    if etat['coupe']:
        compte = 'hors ligne'
    elif t['reste']:
        compte = f'{len(t["reste"])} à faire'
    else:
        compte = ''
    ecrire(d, 452, 26, 28, compte, 'texte', 16, c['doux'], 'r')
    if t['prevues'] and not t['reste'] and len(t['fetes']) < 4:
        ecrire_phrase(d, phrase_du_jour(maintenant), 60 + 38 * len(t['fetes']) + 10, 300, c['texte'])
    rangees = ([(n, True) for n in t['fetes']] + [(n, False) for n in t['reste']])[:MAX_TACHES]
    for i, (nom, fete) in enumerate(rangees):
        y = 60 + 38 * i
        if i == 0 or not (fete or rangees[i - 1][1]):
            d.line((236, y, 451, y), fill=c['ligne'])
        if fete:
            coller(img, f'fete-{mode}', 229, y + 3)
            nom, taille = nettoyer(nom), 18
            while taille > 16 and police('texte-gras', taille).getlength(nom) > 176:
                taille -= 1
            ecrire(d, 266, y + 8, 24, couper(nom, taille, 176, 'texte-gras'), 'texte-gras', taille, c['texte'])
            continue
        point = Image.new('L', (32, 32), 0)
        ImageDraw.Draw(point).ellipse((0, 0, 31, 31), fill=255)
        img.paste(Image.new('RGB', (8, 8), c['point']), (236, y + 15), point.resize((8, 8), Image.LANCZOS))
        ecrire(d, 256, y + 7, 24, couper(nettoyer(nom), 18, 196), 'texte', 18, c['texte'])
    return img


# ---------- Écran ----------
class Ecran:
    """Écrit dans /dev/fb0, sans bureau ni pilote graphique."""

    def __init__(self, chemin='/dev/fb0'):
        self.f = open(chemin, 'r+b', buffering=0)
        v = struct.unpack('40I', fcntl.ioctl(self.f, 0x4600, bytes(160)))  # FBIOGET_VSCREENINFO
        self.l, self.h, self.dx, self.dy, self.bits, self.rouge = v[0], v[1], v[4], v[5], v[6], v[8]
        if self.bits not in (16, 32):
            sys.exit(f'Écran en {self.bits} bits : non géré.')
        self.pas = int(Path(f'/sys/class/graphics/{Path(chemin).name}/stride').read_text())
        dire(f'Écran : {self.l} x {self.h}, {self.bits} bits')

    def montrer(self, img):
        if img.size != (self.l, self.h):
            e = min(self.l / L, self.h / H)
            petit = img.resize((round(L * e), round(H * e)), Image.LANCZOS)
            img = Image.new('RGB', (self.l, self.h))
            img.paste(petit, ((self.l - petit.width) // 2, (self.h - petit.height) // 2))
        data, octets = pixels(img, self.bits, self.rouge), self.bits // 8
        ligne = self.l * octets
        if self.pas == ligne and not self.dx and not self.dy:
            self._ecrire(0, data)
        else:
            for y in range(self.h):
                self._ecrire((y + self.dy) * self.pas + self.dx * octets, data[y * ligne:(y + 1) * ligne])

    def _ecrire(self, ou, data):
        self.f.seek(ou)
        vue = memoryview(data)
        while vue:
            vue = vue[self.f.write(vue):]


def pixels(img, bits, rouge):
    if bits == 32:
        return img.tobytes('raw', 'BGRX' if rouge == 16 else 'RGBX')
    r, v, b = img.split()
    if rouge == 0:
        r, b = b, r
    haut = ImageChops.add(r.point(lambda x: x & 0xF8), v.point(lambda x: x >> 5))
    bas = ImageChops.add(v.point(lambda x: (x & 0x1C) << 3), b.point(lambda x: x >> 3))
    return Image.merge('LA', (bas, haut)).tobytes()


def heure_reglee():
    """Le Zero n'a pas de pile : au démarrage, l'heure est fausse jusqu'à la synchronisation."""
    return Path('/run/systemd/timesync/synchronized').exists()


def afficher():
    reg = Reglages()
    if not reg.kanban:
        sys.exit(f"Adresse du Kanban absente de {REGLAGES}.")
    ecran, donnees = Ecran(), Donnees(reg)
    donnees.demarrer()
    debut, dernier, sure = time.monotonic(), None, False
    while True:
        donnees.change.clear()
        ecoule = time.monotonic() - debut
        sure = sure or heure_reglee() or ecoule > 120
        maintenant = datetime.now()
        if sure and dans(reg.noir, maintenant):
            image = ('noir', maintenant.hour)
            if image != dernier:
                ecran.montrer(Image.new('RGB', (L, H)))
        else:
            mode, etat = 'soir' if dans(reg.soir, maintenant) else 'jour', donnees.etat(maintenant)
            etat['debut'] = ecoule < 90
            clarte = reg.luminosite if dans(reg.attenue, maintenant) else 100
            image = (maintenant.strftime('%Y%m%d%H%M'), mode, clarte, sure, json.dumps(etat, sort_keys=True))
            if image != dernier:
                ecran.montrer(attenuer(dessiner(maintenant, mode, etat, sure), clarte))
        dernier = image
        # Se réveille à la minute suivante, ou dès qu'une donnée arrive.
        maintenant = datetime.now()
        attente = 60 - maintenant.second - maintenant.microsecond / 1e6 + 0.02
        donnees.change.wait(min(attente, 5) if not sure or ecoule < 100 else attente)


def se_connecter():
    reg = Reglages()
    if not reg.kanban:
        sys.exit(f"Adresse du Kanban absente de {REGLAGES}.")
    print(f'Kanban : {reg.kanban}')
    for _ in range(3):
        try:
            jeton = connexion(reg.kanban, getpass.getpass('Mot de passe du Kanban (rien ne s’affiche) : '))
        except (EOFError, KeyboardInterrupt):
            sys.exit('\nAnnulé.')
        except urllib.error.HTTPError as e:
            try:
                raison = json.load(e).get('error')
            except ValueError:
                raison = None
            print(raison or f'Refusé ({e.code}).')
            continue
        except (OSError, ValueError) as e:
            sys.exit(f'Kanban injoignable : {getattr(e, "reason", e)}')
        SESSION.parent.mkdir(parents=True, exist_ok=True)
        tmp = SESSION.with_suffix('.tmp')
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
            f.write(jeton)
        tmp.replace(SESSION)
        n = len(lire_taches(reg.kanban)['reste'])
        print(f'Connecté. À faire aujourd’hui : {n}.')
        return
    sys.exit(1)


def main():
    p = argparse.ArgumentParser(description='Cadran de bureau')
    p.add_argument('--connexion', action='store_true', help='se connecter au Kanban')
    p.add_argument('--image', metavar='FICHIER', help="dessiner l'écran dans une image")
    a = p.parse_args()
    if a.connexion:
        se_connecter()
    elif a.image:
        reg = Reglages()
        d, maintenant = Donnees(reg), datetime.now()
        for lire in (d._taches, d._meteo):
            try:
                lire()
            except Exception as e:
                print(f'{type(e).__name__} {e}', file=sys.stderr)
        dessiner(maintenant, 'soir' if dans(reg.soir, maintenant) else 'jour', d.etat(maintenant)).save(a.image)
    else:
        afficher()


if __name__ == '__main__':
    main()
