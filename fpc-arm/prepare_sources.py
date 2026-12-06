"""Fetch pinned upstream sources/bootstrap; preserve an existing local source tree."""
from pathlib import Path
import hashlib
import subprocess
import urllib.request
import zipfile

ROOT=Path(__file__).resolve().parent
COMMIT='0d122c49534b480be9284c21bd60b53d99904346'
BOOTSTRAP_URL='https://downloads.freepascal.org/fpc/dist/3.2.2/bootstrap/i386-win32-ppc386-3.2.2.zip'
# SHA-256 recorded from the official HTTPS download used for this build.
BOOTSTRAP_SHA256='c25b055c1595af94eefcad92445d8027f87dd9868d71521b0fe36052add10b77'

def main():
    downloads=ROOT/'downloads'
    downloads.mkdir(exist_ok=True)
    archive=downloads/'bootstrap.zip'
    if not archive.exists():
        temporary=downloads/'bootstrap.zip.partial'
        with urllib.request.urlopen(BOOTSTRAP_URL,timeout=60) as response, temporary.open('wb') as f:
            while chunk:=response.read(1024*1024):
                f.write(chunk)
        assert hashlib.sha256(temporary.read_bytes()).hexdigest()==BOOTSTRAP_SHA256
        temporary.replace(archive)
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==BOOTSTRAP_SHA256
    (ROOT/'bootstrap').mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        (ROOT/'bootstrap/ppc386.exe').write_bytes(z.read('ppc386.exe'))
    if not (ROOT/'source').exists():
        subprocess.run(['git','-c','http.sslBackend=openssl','clone','--depth','1',
                        '--branch','release_3_2_2','https://gitlab.com/freepascal.org/fpc/source.git',
                        str(ROOT/'source')],check=True)
    actual=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT/'source',text=True).strip()
    assert actual==COMMIT, f'Unexpected source revision {actual}; local files left intact'
    print('Pinned FPC 3.2.2 sources and verified Windows bootstrap are ready.')

if __name__=='__main__':
    main()
