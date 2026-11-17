"""Explicit owner-selected cover images for exact imported album folders."""
import base64
import binascii
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid

from api import biggy_music_import as music

MAX_IMAGE = 4 * 1024 * 1024
MAX_REQUEST = 6 * 1024 * 1024


class ArtworkFailure(ValueError):
    pass


def decode_image(image):
    if not isinstance(image, dict) or set(image) not in ({'mime', 'data'}, {'mime', 'data', 'credit'}) or image['mime'] not in ('image/png','image/jpeg','image/webp'):
        raise ArtworkFailure('Choose a PNG, JPEG or WebP image, at most 4 MB')
    credit = image.get('credit', '')
    if not isinstance(credit, str) or len(credit) > 1500 or any(ord(c) < 32 and c not in '\n\t' for c in credit):
        raise ArtworkFailure('Image credit must be text up to 1500 characters')
    if not isinstance(image['data'], str) or len(image['data']) > (MAX_IMAGE + 2) // 3 * 4:
        raise ArtworkFailure('Image exceeds 4 MB')
    try:
        data = base64.b64decode(image['data'], validate=True)
    except (binascii.Error, ValueError) as error:
        raise ArtworkFailure('Invalid image data') from error
    if not 0 < len(data) <= MAX_IMAGE:
        raise ArtworkFailure('Image exceeds 4 MB or is empty')
    valid = (image['mime']=='image/png' and data.startswith(b'\x89PNG\r\n\x1a\n') or
             image['mime']=='image/jpeg' and data.startswith(b'\xff\xd8\xff') or
             image['mime']=='image/webp' and data[:4]==b'RIFF' and data[8:12]==b'WEBP')
    if not valid:
        raise ArtworkFailure('Image contents do not match its format')
    return data


def normalized_image(data, mime, directory):
    source = directory / 'owner-image'
    source.write_bytes(data)
    command = [music.FFPROBE,'-v','error','-protocol_whitelist','file,pipe','-show_entries','stream=codec_name,codec_type,width,height','-of','json',str(source)]
    try:
        probe = json.loads(subprocess.run(command,capture_output=True,timeout=15,check=True).stdout)
        streams = probe.get('streams',[])
        expected = {'image/png':'png','image/jpeg':'mjpeg','image/webp':'webp'}[mime]
        if len(streams)!=1 or streams[0].get('codec_name')!=expected:
            raise ArtworkFailure('Unsupported image content')
        width,height = streams[0].get('width',0),streams[0].get('height',0)
        if not 0 < width <= 4096 or not 0 < height <= 4096 or width*height > 16000000:
            raise ArtworkFailure('Image dimensions exceed 4096 pixels or 16 megapixels')
        output = directory / 'cover.png'
        subprocess.run([music.FFMPEG,'-nostdin','-v','error','-protocol_whitelist','file,pipe','-i',str(source),'-map_metadata','-1','-frames:v','1','-threads','1','-vf',"scale=w='min(1024,iw)':h='min(1024,ih)':force_original_aspect_ratio=decrease",'-n',str(output)],capture_output=True,timeout=20,check=True)
        if not 0 < output.stat().st_size <= 8*1024*1024:
            raise ArtworkFailure('Normalized image is too large')
        return output,{'width':width,'height':height,'original_sha256':hashlib.sha256(data).hexdigest(),'stored_sha256':hashlib.sha256(output.read_bytes()).hexdigest()}
    except (OSError,subprocess.SubprocessError,ValueError,KeyError) as error:
        if isinstance(error,ArtworkFailure):raise
        raise ArtworkFailure('Image could not be decoded safely') from error


def attach(job_id, track_id, image, manager=None):
    manager = manager or music.MANAGER
    data = decode_image(image)
    if not isinstance(track_id,str) or len(track_id)>600:
        raise ArtworkFailure('Choose an imported track from the target album')
    job = manager.status(job_id)
    item = next((i for i in job['items'] if i['id']==track_id and i['state'] in ('imported','duplicate')),None)
    if not item:
        raise ArtworkFailure('Import a track from this album before saving its image')
    relative = item.get('path','')
    if not re.fullmatch(r'Biggy Imports/[a-f0-9]{64}/track\.(?:mp3|ogg|oga|flac|wav|opus|m4a)',relative):
        raise ArtworkFailure('Imported album path is invalid')
    target = manager.music_root / relative
    if not target.parent.is_dir():raise ArtworkFailure('Imported album folder is unavailable')
    manager.dirs()
    music.secure_directory(target.parent)
    lock_fd=os.open(manager.state_root/'import.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(lock_fd,'a') as guard, tempfile.TemporaryDirectory(prefix='artwork-',dir=manager.state_root) as temp:
        try:
            fcntl.flock(guard,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ArtworkFailure('Another music operation is active; retry this same image after it completes') from error
        folder_fd = os.open(target.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            fd=os.open('attribution.json',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=folder_fd)
            with os.fdopen(fd) as handle:
                if os.fstat(handle.fileno()).st_size>1048576:raise ArtworkFailure('Album attribution exceeds the limit')
                manifest=json.load(handle)
            if manifest.get('file_id')!=track_id or not manifest.get('imported') or target.is_symlink() or not target.is_file():
                raise ArtworkFailure('The saved album differs from this selection; existing artwork is unchanged')
            normalized,receipt=normalized_image(data,image['mime'],Path(temp))
            cover=target.with_name('cover.png')
            if cover.exists() or cover.is_symlink():
                if cover.is_symlink() or not cover.is_file() or cover.stat().st_size>8*1024*1024 or hashlib.sha256(cover.read_bytes()).hexdigest()!=receipt['stored_sha256']:
                    raise ArtworkFailure('This album folder already has different artwork; it was not overwritten')
                state='duplicate'
            else:
                # Standard folder art is discovered by Navidrome's native Albums
                # view. Refuse any existing image/sidecar instead of overwriting.
                for name in os.listdir(folder_fd):
                    if name.lower().endswith(('.jpg','.jpeg','.png','.webp')):
                        raise ArtworkFailure('This album folder already has artwork; it was not overwritten')
                receipt.update(source='owner-selected image',credit=image.get('credit', '').strip(),credit_scope='User-supplied credit/permission declaration; no remote rights inferred',album=manifest.get('tags',{}).get('album'),album_artist=manifest.get('tags',{}).get('album_artist'),track_id=track_id,created_at=time.time(),stored_filename='cover.png')
                sidecar_created=False
                try:
                    try:
                        fd=os.open('biggy-artwork.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644,dir_fd=folder_fd)
                        sidecar_created=True
                        with os.fdopen(fd,'w') as handle:
                            json.dump(receipt,handle,indent=2);handle.flush();os.fsync(handle.fileno())
                    except FileExistsError:
                        # Resume only this exact image/track's interrupted commit.
                        fd=os.open('biggy-artwork.json',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=folder_fd)
                        with os.fdopen(fd) as handle:
                            if os.fstat(handle.fileno()).st_size>65536:raise ArtworkFailure('Artwork attribution exceeds the limit') from None
                            prior=json.load(handle)
                        if prior.get('track_id')!=track_id or prior.get('stored_sha256')!=receipt['stored_sha256']:
                            raise ArtworkFailure('Existing artwork attribution differs; it was not overwritten') from None
                    os.link(normalized,'cover.png',dst_dir_fd=folder_fd,follow_symlinks=False)
                except Exception:
                    if sidecar_created:
                        with contextlib.suppress(OSError):os.unlink('biggy-artwork.json',dir_fd=folder_fd)
                    raise
                state='attached'
        finally:
            os.close(folder_fd)
    try:scan=manager.scanner()
    except Exception:scan=False
    return {'state':state,'credit_preserved':True,'album':manifest.get('tags',{}).get('album'),'cover_path':str(cover.relative_to(manager.music_root)),
            'scan_requested':scan,'note':('Image saved; library scan requested. Reopen Albums after scanning to refresh. Playback was not changed.' if scan else 'Image saved; automatic scan request was unavailable. The cover will appear after a scheduled or manual Navidrome scan and Albums refresh. Playback was not changed.')}


def handle_http(handler,parsed,method,respond):
    if method!='POST' or not handler.headers.get('Origin'):
        return respond(handler,{'error':'Explicit same-origin Save album image action required'},status=405)
    try:
        if handler.headers.get('Content-Type','').split(';')[0]!='application/json' or handler.headers.get('Transfer-Encoding'):
            raise ArtworkFailure('JSON image selection required')
        size=int(handler.headers.get('Content-Length','0'))
        if not 1 <= size <= MAX_REQUEST:raise ArtworkFailure('Image request exceeds the limit')
        data=json.loads(handler.rfile.read(size))
        if set(data)!={'action','job_id','track_id','image'} or data['action']!='attach_album_artwork':
            raise ArtworkFailure('Explicit selected album image required')
        if not isinstance(data['job_id'],str) or str(uuid.UUID(data['job_id']))!=data['job_id']:
            raise ArtworkFailure('Invalid import job identity')
        return respond(handler,attach(data['job_id'],data['track_id'],data['image']))
    except (ValueError,TypeError,KeyError) as error:
        return respond(handler,{'error':str(error) if isinstance(error,ArtworkFailure) else 'Invalid selected album image'},status=400)
    except OSError:
        return respond(handler,{'error':'Artwork storage unavailable; existing music and artwork were not overwritten'},status=503)
