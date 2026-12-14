"""Échanges FTP avec la PS3 (serveur FTP de webMAN MOD, multiMAN ou IRISMAN).

Les trophées d'un profil sont dans /dev_hdd0/home/<n° de profil>/trophy/<NPWRxxxxx_00>/.
"""
from __future__ import annotations

import ftplib
import os
import posixpath
import re
import socket
from concurrent.futures import ThreadPoolExecutor

HOME = "/dev_hdd0/home"
# dossiers système : jamais d'écriture ni de suppression
PROTECTED = ("/dev_flash", "/dev_flash2", "/dev_flash3", "/dev_blind")
SHORTCUTS = [("Mon profil", "{home}"), ("Trophées", "{home}/trophy"), ("Sauvegardes", "{home}/savedata"),
             ("Jeux PSN / MAJ", "/dev_hdd0/game"), ("Jeux (backups)", "/dev_hdd0/GAMES"),
             ("ISO PS3", "/dev_hdd0/PS3ISO"), ("Clé USB", "/dev_usb000"), ("Disque", "/dev_hdd0"), ("Racine", "/")]


def is_protected(path: str) -> bool:
    p = "/" + path.strip("/")
    return (any(p == d or p.startswith(d + "/") for d in PROTECTED) or p in ("/", "/dev_hdd0", HOME)
            or re.fullmatch(HOME + r"/\d{8}", p) is not None)


def local_ip() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # aucun paquet envoyé : sert juste à connaître l'interface
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def _probe(ip: str, port: int, timeout: float) -> tuple[str, str] | None:
    try:
        with socket.create_connection((ip, port), timeout=timeout) as c:
            c.settimeout(timeout * 3)
            banner = c.recv(256).decode(errors="replace").strip()
            return ip, banner
    except OSError:
        return None


def find_ps3(port: int = 21, timeout: float = 0.35, base: str | None = None) -> list[tuple[str, str]]:
    """Cherche les serveurs FTP du réseau local (même /24 que le Mac). Les PS3 (webMAN, multiMAN,
    IRISMAN…) passent en premier. Retourne [(ip, message d'accueil)]."""
    me = base or local_ip()
    if not me:
        return []
    net = me.rsplit(".", 1)[0]
    ips = [f"{net}.{i}" for i in range(1, 255) if f"{net}.{i}" != me]
    with ThreadPoolExecutor(64) as ex:
        found = [r for r in ex.map(lambda ip: _probe(ip, port, timeout), ips) if r]
    ps3 = re.compile(r"webman|multiman|irisman|ps3|rebug|cobra|mamba|sony", re.I)
    return sorted(found, key=lambda r: (not ps3.search(r[1]), [int(x) for x in r[0].split(".")]))


class _PatientFTP(ftplib.FTP):
    """Le serveur FTP de webMAN n'a que quelques connexions de données : quand on enchaîne beaucoup
    de petits fichiers, il répond parfois « 421 Could not create socket » ou « 425 ». Rien n'a encore
    été transféré à ce moment-là : on attend un peu (au besoin on se reconnecte) et on réessaie."""
    tries = 6

    def ntransfercmd(self, cmd, rest=None):
        import time
        for k in range(self.tries):
            try:
                return super().ntransfercmd(cmd, rest)
            except (ftplib.error_temp, OSError, EOFError) as e:
                if k == self.tries - 1 or (isinstance(e, ftplib.error_temp) and str(e)[:3] not in ("421", "425", "426")):
                    raise
                time.sleep(0.8 * (k + 1))
                if str(e).startswith("421") or not isinstance(e, ftplib.error_temp):
                    self._relogin()

    def _relogin(self):
        cwd = getattr(self, "_last_cwd", None)
        try:
            self.close()
        except Exception:
            pass
        ftplib.FTP.connect(self, self._host_port[0], self._host_port[1], timeout=self._tmo)
        self.login()
        self.set_pasv(True)
        if cwd:
            try:
                super().cwd(cwd)
            except ftplib.all_errors:
                pass

    def cwd(self, dirname):
        r = super().cwd(dirname)
        self._last_cwd = dirname if dirname.startswith("/") else None
        return r


class PS3FTP:
    def __init__(self, host: str, port: int = 21, timeout: float = 60):
        self.host, self.port, self.timeout = host.strip(), port, timeout
        self.errors: list[str] = []
        self._open()

    def _open(self):
        self.ftp = _PatientFTP()
        self.ftp._host_port, self.ftp._tmo = (self.host, self.port), self.timeout
        self.ftp.connect(self.host, self.port, timeout=self.timeout)
        self.ftp.login()  # anonyme, comme webMAN / multiMAN
        self.ftp.set_pasv(True)

    def reconnect(self):
        try:
            self.ftp.close()
        except Exception:
            pass
        self._open()

    def close(self):
        try:
            self.ftp.quit()
        except Exception:
            self.ftp.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # -- listes ---------------------------------------------------------------
    def _names(self, path: str) -> list[tuple[str, bool]]:
        """[(nom, est_un_dossier)] — LIST, compatible avec les serveurs FTP des PS3."""
        lines: list[str] = []
        self.ftp.cwd(path)  # certains serveurs PS3 ignorent le chemin passé à LIST
        self.ftp.retrlines("LIST", lines.append)
        out = []
        for l in lines:
            parts = l.split(None, 8)
            if len(parts) < 9:
                continue
            name = parts[8]
            if name in (".", ".."):
                continue
            out.append((name, l.startswith("d")))
        return out

    def chmod(self, path: str, mode: str = "777") -> bool:
        """Droits d'accès (SITE CHMOD, géré par webMAN / multiMAN). Les fichiers créés par FTP n'ont pas
        toujours les droits de ceux écrits par la console."""
        try:
            self.ftp.sendcmd(f"SITE CHMOD {mode} {path}")
            return True
        except Exception:
            return False

    def perms(self, path: str) -> dict[str, str]:
        """{nom: droits « drwxr-xr-x »} d'un dossier."""
        lines: list[str] = []
        self.ftp.cwd(path)
        self.ftp.retrlines("LIST", lines.append)
        return {l.split(None, 8)[8]: l.split(None, 1)[0] for l in lines if len(l.split(None, 8)) >= 9}

    def listdir(self, path: str) -> list[tuple[str, bool, int]]:
        """[(nom, est_un_dossier, taille)] triés : dossiers d'abord."""
        lines: list[str] = []
        self.ftp.cwd(path)
        self.ftp.retrlines("LIST", lines.append)
        out = []
        for l in lines:
            parts = l.split(None, 8)
            if len(parts) < 9 or parts[8] in (".", ".."):
                continue
            try:
                size = int(parts[4])
            except ValueError:
                size = 0
            out.append((parts[8], l.startswith("d"), size))
        return sorted(out, key=lambda e: (not e[1], e[0].lower()))

    def read_text(self, path: str) -> str:
        buf = bytearray()
        self.ftp.retrbinary(f"RETR {path}", buf.extend)
        return buf.decode("utf-8", "replace").strip("\0 \r\n")

    def profile_names(self) -> dict[str, str]:
        """{n° de profil: nom affiché sur la PS3} (fichier localusername)."""
        out = {}
        for p in self.profiles():
            try:
                out[p] = self.read_text(f"{HOME}/{p}/localusername")
            except Exception:
                out[p] = ""
        return out

    # -- explorateur ------------------------------------------------------------
    def download_file(self, remote: str, local: str, progress=None) -> None:
        os.makedirs(os.path.dirname(local) or ".", exist_ok=True)
        for attempt in (1, 2):
            try:
                with open(local, "wb") as f:
                    def w(chunk):
                        f.write(chunk)
                        if progress:
                            progress(len(chunk), remote)
                    self.ftp.retrbinary(f"RETR {remote}", w, blocksize=65536)
                return
            except (OSError, EOFError, ftplib.error_temp) as e:  # délai dépassé, connexion coupée…
                if attempt == 2:
                    raise
                self.reconnect()

    def download_tree(self, remote: str, local: str, progress=None) -> None:
        os.makedirs(local, exist_ok=True)
        for name, is_dir, _ in self.listdir(remote):
            r, l = f"{remote.rstrip('/')}/{name}", os.path.join(local, name)
            if is_dir:
                self.download_tree(r, l, progress)
            else:
                self.download_file(r, l, progress)

    def upload_file(self, local: str, remote: str, progress=None) -> None:
        if is_protected(posixpath.dirname(remote)) and not posixpath.dirname(remote).startswith("/dev_hdd0"):
            raise PermissionError(f"Écriture interdite dans {posixpath.dirname(remote)} (dossier système)")
        with open(local, "rb") as f:
            def cb(chunk):
                if progress:
                    progress(len(chunk), remote)
            self.ftp.storbinary(f"STOR {remote}", f, blocksize=65536, callback=cb)
        self.chmod(remote)

    def upload_tree(self, local: str, remote_parent: str, progress=None) -> str:
        dst = f"{remote_parent.rstrip('/')}/{os.path.basename(os.path.normpath(local))}"
        self._mkdirs(dst)
        self.chmod(dst)
        for n in sorted(os.listdir(local)):
            if n.startswith(".") or n.upper() == "PARAM.SFO_ORIGINAL":
                continue
            p = os.path.join(local, n)
            if os.path.isdir(p):
                self.upload_tree(p, dst, progress)
            else:
                self.upload_file(p, f"{dst}/{n}", progress)
        return dst

    def mkdir(self, path: str) -> None:
        if is_protected(posixpath.dirname(path)) and not posixpath.dirname(path).startswith("/dev_hdd0"):
            raise PermissionError("Dossier système : création interdite")
        self.ftp.mkd(path)

    def delete(self, path: str, is_dir: bool) -> None:
        if is_protected(path):
            raise PermissionError(f"Suppression interdite : {path} (dossier système)")
        if not is_dir:
            self.ftp.delete(path)
            return
        for name, d, _ in self.listdir(path):
            self.delete(f"{path.rstrip('/')}/{name}", d)
        # listdir() est entré dans le dossier : la PS3 refuse de supprimer le dossier courant
        self.ftp.cwd(posixpath.dirname(path.rstrip("/")) or "/")
        try:
            self.ftp.rmd(path)
        except ftplib.error_perm:
            self.ftp.rmd(posixpath.basename(path.rstrip("/")))

    def tree_size(self, remote: str) -> int:
        tot = 0
        for name, is_dir, size in self.listdir(remote):
            tot += self.tree_size(f"{remote.rstrip('/')}/{name}") if is_dir else size
        return tot

    def backup_profile(self, profile: str, dest: str, progress=None) -> list[str]:
        """Copie trophy/, savedata/, exdata/, localusername du profil + xRegistry.sys."""
        done = []
        for sub in ("trophy", "savedata", "exdata"):
            r = f"{HOME}/{profile}/{sub}"
            try:
                if self.exists(r):
                    self.download_tree(r, os.path.join(dest, sub), progress)
                    done.append(sub)
            except Exception as e:  # on continue avec le reste
                self.errors.append(f"{sub} : {e}")
                try:
                    self.reconnect()
                except Exception:
                    pass
        for r, l in ((f"{HOME}/{profile}/localusername", "localusername"),
                     ("/dev_flash2/etc/xRegistry.sys", "xRegistry.sys")):
            try:
                self.download_file(r, os.path.join(dest, l), progress)
                done.append(l)
            except Exception:
                pass
        return done

    def account_ids(self) -> dict[str, str]:
        """IDs de compte PSN des profils, lus dans /dev_flash2/etc/xRegistry.sys (lecture seule)."""
        buf = bytearray()
        self.ftp.retrbinary("RETR /dev_flash2/etc/xRegistry.sys", buf.extend)
        return xregistry_accounts(bytes(buf))

    def request_db_rebuild(self) -> None:
        """Au prochain démarrage, la PS3 reconstruit sa base de données (comme l'option 4 du
        Recovery Mode) : fichier /dev_hdd0/mms/db.err contenant 00 00 03 E9."""
        import io
        self._mkdirs("/dev_hdd0/mms")
        self.ftp.storbinary("STOR /dev_hdd0/mms/db.err", io.BytesIO(bytes.fromhex("000003E9")))

    def profiles(self) -> list[str]:
        return sorted(n for n, d in self._names(HOME) if d and re.fullmatch(r"\d{8}", n))

    def trophy_sets(self, profile: str) -> list[str]:
        return sorted(n for n, d in self._names(f"{HOME}/{profile}/trophy") if d and n.upper().startswith("NP"))

    # -- transferts -------------------------------------------------------------
    def _mkdirs(self, path: str):
        cur = ""
        for part in path.strip("/").split("/"):
            cur += "/" + part
            try:
                self.ftp.mkd(cur)
            except ftplib.error_perm:
                pass

    def exists(self, path: str) -> bool:
        try:
            self.ftp.cwd(path)
            return True
        except ftplib.error_perm:
            return False

    def download_set(self, profile: str, np_id: str, dest_parent: str, progress=None) -> str:
        src = f"{HOME}/{profile}/trophy/{np_id}"
        dst = os.path.join(dest_parent, np_id)
        os.makedirs(dst, exist_ok=True)
        files = [n for n, d in self._names(src) if not d]
        for k, n in enumerate(files):
            with open(os.path.join(dst, n), "wb") as f:
                self.ftp.retrbinary(f"RETR {src}/{n}", f.write)
            if progress:
                progress(k + 1, len(files), n)
        return dst

    def sync_set(self, profile: str, np_id: str, dest_parent: str, progress=None) -> str:
        """Comme download_set, mais ne retélécharge pas les images déjà présentes (beaucoup plus rapide)."""
        src = f"{HOME}/{profile}/trophy/{np_id}"
        dst = os.path.join(dest_parent, np_id)
        os.makedirs(dst, exist_ok=True)
        files = [n for n, d in self._names(src) if not d
                 and not n.startswith(".") and n.upper() != "PARAM.SFO_ORIGINAL"]  # pas les fichiers parasites
        for k, n in enumerate(files):
            local = os.path.join(dst, n)
            if n.upper().endswith(".PNG") and os.path.exists(local):
                continue
            # téléchargé à côté puis remplacé d'un coup : une coupure ne laisse jamais un fichier vide
            tmp = local + ".part"
            self.download_file(f"{src}/{n}", tmp)
            os.replace(tmp, local)
            if progress:
                progress(k + 1, len(files), n)
        return dst

    def savedata_dirs(self, profile: str) -> list[str]:
        try:
            return sorted(n for n, d in self._names(f"{HOME}/{profile}/savedata") if d)
        except ftplib.error_perm:
            return []

    def clean_set(self, remote_dir: str, keep: set | None = None) -> list[str]:
        """Supprime d'un dossier de trophées de la PS3 les fichiers qui n'ont rien à y faire : fichiers
        cachés « ._* » créés par macOS sur les clés USB, .DS_Store, PARAM.SFO_ORIGINAL… La console saute
        les dossiers qui en contiennent lors de la reconstruction de sa base."""
        removed = []
        try:
            names = [n for n, d in self._names(remote_dir) if not d]
        except ftplib.error_perm:
            return removed
        for n in names:
            junk = n.startswith(".") or n.upper() == "PARAM.SFO_ORIGINAL" or n in ("Thumbs.db", "desktop.ini")
            if junk:
                try:
                    self.ftp.delete(f"{remote_dir}/{n}")
                    removed.append(n)
                except ftplib.all_errors:
                    pass
        return removed

    def upload_set(self, local_dir: str, profile: str, progress=None) -> str:
        """Envoie un dossier NPWRxxxxx_00 (fichiers du dossier uniquement, pas les sous-dossiers)."""
        np_id = os.path.basename(os.path.normpath(local_dir))
        dst = f"{HOME}/{profile}/trophy/{np_id}"
        self._mkdirs(dst)
        files = sorted(f for f in os.listdir(local_dir)
                       if os.path.isfile(os.path.join(local_dir, f)) and not f.startswith(".")
                       and f.upper() != "PARAM.SFO_ORIGINAL")
        self.clean_set(dst, keep=set(files))
        # PARAM.PFD en dernier : la signature n'est complète qu'une fois tous les fichiers arrivés
        files.sort(key=lambda f: f.upper() == "PARAM.PFD")
        self.chmod(dst)
        for k, n in enumerate(files):
            with open(os.path.join(local_dir, n), "rb") as f:
                self.ftp.storbinary(f"STOR {dst}/{n}", f)
            self.chmod(f"{dst}/{n}")
            if progress:
                progress(k + 1, len(files), n)
        return dst


def xregistry_accounts(data: bytes) -> dict[str, str]:
    """{n° de profil: ID de compte PSN} lus dans xRegistry.sys (/setting/user/XXXXXXXX/npaccount/accountid)."""
    import struct
    out = {}
    for m in re.finditer(rb"/setting/user/(\d{8})/npaccount/accountid\x00", data):
        pos = m.start()
        for start in range(pos - 8, pos):
            pat = struct.pack(">H", start - 0x10)
            i = 0xFFF0
            while True:
                j = data.find(pat, i)
                if j < 0:
                    break
                ln, t = struct.unpack(">H", data[j + 4:j + 6])[0], data[j + 6:j + 7]
                if ln == 17 and t == b"\x02":
                    v = data[j + 7:j + 23].decode("ascii", "ignore").lower()
                    if re.fullmatch(r"[0-9a-f]{16}", v) and v != "0" * 16:
                        out[m.group(1).decode()] = v
                i = j + 1
    return out


def webman_restart(host: str, timeout: float = 4) -> bool:
    """Redémarre la PS3 via la commande web de webMAN MOD (/restart.ps3). False si pas de réponse."""
    import urllib.request
    try:
        urllib.request.urlopen(f"http://{host.strip()}/restart.ps3", timeout=timeout).read(64)
        return True
    except Exception as e:
        # la console coupe souvent la connexion en redémarrant : ce n'est pas un échec
        return "reset" in str(e).lower() or "closed" in str(e).lower() or "remote end" in str(e).lower()
