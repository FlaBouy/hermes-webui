"""Read-only configuration for the private pedal/sidecar Stop channel.

No file is created or credential provisioned here. The configuration must be
explicitly installed and independently reviewed before either process uses it.
"""
import hashlib,os,re,stat,subprocess
from pathlib import Path

class PedalConfigRefused(ValueError):pass

def credential_from_file(path):
    if not isinstance(path,str) or not os.path.isabs(path):raise PedalConfigRefused('pedal_credential_unavailable')
    parent=Path(path).parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or parent.st_mode&0o077:raise PedalConfigRefused('pedal_credential_unavailable')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1 or st.st_size>128:raise PedalConfigRefused('pedal_credential_unavailable')
        data=os.read(fd,129)
    finally:os.close(fd)
    try:value=data.decode('ascii')
    except UnicodeDecodeError:raise PedalConfigRefused('pedal_credential_unavailable') from None
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',value):raise PedalConfigRefused('pedal_credential_unavailable')
    return value

def boot_identifier():
    try:
        # Fixed executable/arguments; no shell and no user or secret data.
        raw=subprocess.check_output(['/usr/sbin/sysctl','-n','kern.boottime'],timeout=2)
    except Exception:raise PedalConfigRefused('boot_identity_unavailable') from None
    if not re.search(rb'\bsec\s*=\s*\d+\s*,\s*usec\s*=\s*\d+',raw) or len(raw)>512:raise PedalConfigRefused('boot_identity_unavailable')
    # Hash only the numeric boot tuple: human-readable decoration may vary.
    match=re.search(rb'\bsec\s*=\s*(\d+)\s*,\s*usec\s*=\s*(\d+)',raw)
    return hashlib.sha256(match.group(1)+b':'+match.group(2)).hexdigest()
