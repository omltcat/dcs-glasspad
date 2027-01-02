"""F-16C direct instruments. The local launcher supplies an opt-in DX11 reader.

The ordinary launcher never imports that reader or touches the add-on. All
clients share a single set of instrument channels.
"""

import threading
import time


def find_views(rows):
    """Identify one fresh sequence of three native and supersampled pairs.

    View IDs are local to the current DCS session. Reject missing partners,
    ambiguous matches and formats not observed on this build.
    """
    views = {key: size for key, size, fmt, age, _ in rows
             if fmt == 26 and (age >> 16) == 1 and (age & 65535) <= 5}
    # v4 assigns IDs to rectangular views as well. They can occur between
    # two F-16 resources, so compare order among instrument candidates only.
    keys=sorted(k for k in views if views[k] in (480,1440))
    matches=[keys[i:i+6:2] for i in range(len(keys)-5)
             if [views[k] for k in keys[i:i+6]]==[480,1440]*3]
    return tuple(matches[0]) if len(matches)==1 else None


def is_ehsi(img):
    """Check the fixed aircraft and cardinal tick marks on this F-16C compass."""
    if img.shape[:2] != (480, 480):
        return False

    def white(region):
        return (region[:, :, :3].min(axis=2) >= 185).sum()

    center = white(img[218:262, 218:262])
    return (220 <= center <= 720 and white(img[238:242, 4:26]) >= 60
            and white(img[238:242, 454:476]) >= 60)


def reload_layout(rows):
    """Reloads may keep the high resolution views but rebuild only the native set.
    Look for complete triples. IDs are transient and other panels can be blank.
    """
    active = sorted((key, size) for key, size, fmt, age, _ in rows
                    if fmt == 26 and age >> 16 == 1 and age & 65535 <= 5)
    refs = tuple(key for key, size in active if size == 1440)
    native = [key for key, size in active if size == 480]
    if len(refs) != 3 or not 3 <= len(native) <= 12:
        return None
    # Probe each plausible consecutive native triple, newest first.
    batches = [tuple(native[i:i+3]) for i in range(len(native)-2)]
    return (refs, tuple(reversed(batches))) if batches else None


def signature(image):
    """Pool into a 60 x 60 brightness map once per reacquisition, never on steady frames."""
    import numpy as np
    size = image.shape[0]
    if size not in (480,1440) or image.shape != (size,size,4):
        raise ValueError('Unexpected view dimensions')
    # Use a single compact intensity map. No screen content is retained.
    pixels = np.maximum(np.maximum(image[:,:,0],image[:,:,1]),image[:,:,2])
    pooled = pixels.reshape(60,size//60,60,size//60).sum(axis=(1,3),dtype=np.float32)
    norm = float(np.sqrt((pooled*pooled).sum()))
    return pooled/norm if norm else None


def paired(refs, images):
    """Accept the known L, R, HSI creation order only after checking the picture.
    A dark display must also be dark in the corresponding reference. A positive
    match for at least one MFD and the compass is required.
    """
    if len(images)!=3 or not is_ehsi(images[2]) or refs[2] is None:
        return False
    found = 0
    for i,image in enumerate(images):
        actual = signature(image)
        if actual is None or refs[i] is None:
            if actual is not refs[i]:
                return False
            continue
        score = float((actual*refs[i]).sum())
        if score < (.83 if i==2 else .72):
            return False
        if i<2:
            other=refs[1-i]
            if other is not None and score < float((actual*other).sum())+.04:
                return False
            found += 1
    return found > 0


class Reacquire:
    """Non-blocking, bounded instrument lookup. An in-flight sample is never sent to the iPad."""

    def __init__(self):
        self.layout = self.pending = self.verified = self.refs = None
        self.index = -1
        self.deadline = self.retry = 0.0

    def resolve(self, reader, header, rows, unavailable):
        original = find_views(rows)
        if original:
            if self.layout:
                self.__init__()
            return original
        layout = reload_layout(rows)
        if layout != self.layout:
            self.__init__()
            self.layout = layout
        if not layout:
            return None
        if self.verified:
            return self.verified
        now=time.monotonic()
        if now < self.retry:
            return None
        refs, groups = layout
        if not self.pending:
            ids=refs if self.index<0 else groups[self.index]
            reader.select(ids)
            self.pending=ids
            self.deadline=now+.8
            return None
        frames=None
        if (header[22] and header[22]==header[23] and
                header[4:7]==header[7:10]==self.pending):
            try:
                frames=reader.read()
                if isinstance(reader,V4Flight) and any(a is None for a in reader.images):
                    frames=None
            except unavailable:
                pass
        if frames is None and now<self.deadline:
            return None
        self.pending=None
        if self.index<0:
            if frames is not None and len(frames)==3 and all(im.shape==(1440,1440,4) for im in frames):
                self.refs=[signature(im) for im in frames]
                self.index=0
            else:
                self.retry=now+1
            return None
        if frames is not None and paired(self.refs,frames):
            self.verified=groups[self.index]
            self.refs=None
            return self.verified
        self.index+=1
        if self.index==len(groups):
            self.retry=now+1
            self.refs=None
            self.index=-1
        return None


class V4Flight:
    """F-16 profile on the shared v4 catalog. Keep independent frames per display.
    Slots 0..2 belong to instrument delivery, 3..5 to reload detection and 7
    to the optional RWR reader. Never write the RWR request here.
    """
    def __init__(self, pid, driver):
        Reader = driver.catalog_api.Reader
        self.api=Reader(pid)
        self.driver=driver
        self.ids=None
        self.images=[None]*3
        self.ages=[0.]*3
        self.first=0

    def close(self):
        try:
            for i in range(6):
                self.api.poll(i,None)
        except self.driver.catalog_api.Unavailable:
            pass
        finally:
            self.api.close()

    def catalog(self):
        rows=self.api.catalog()
        if rows is None:
            raise self.driver.Unavailable("Catalog busy")
        self.refs={r.id for r in rows if r.width==r.height==1440}
        # Only the F-16-specific MFD/EHSI selector uses this projection.
        # The RWR inspector sees the entire unmodified rectangular catalog.
        views=[(r.id,r.width,r.format,(r.samples<<16)|r.age,r.name) for r in rows
               if r.width==r.height and r.width in (480,1440)]
        head=[0]*24
        if self.ids:
            head[4:10]=self.ids*2
            head[22:24]=[1,1]
        return tuple(head),views

    def select(self, ids):
        if self.ids==ids:return
        first=3 if ids[0] in self.refs else 0
        if first!=self.first:
            for i in range(3):self.api.poll(i+self.first,None)
        self.images=[None]*3
        self.ages=[0.]*3
        self.ids=ids
        self.first=first
        for i,key in enumerate(ids):self.api.poll(first+i,key)

    def read(self):
        import numpy as np
        now=time.monotonic()
        changed=False
        for i,key in enumerate(self.ids):
            status,im=self.api.poll(i+self.first,key)
            if im:
                self.images[i]=np.frombuffer(im.bgra,np.uint8).reshape(im.height,im.width,4)
                self.ages[i]=now
                changed=True
            elif now-self.ages[i]>.24:
                if self.images[i] is not None:changed=True
                self.images[i]=None
        if not changed:return None
        if self.first:
            return list(self.images) if all(a is not None for a in self.images) else None
        if not any(a is not None for a in self.images):return None
        return [a if a is not None else np.zeros((480,480,4),np.uint8) for a in self.images]


class TextureSource:
    """Share only the latest verified PNG. A disconnected viewer owns no mapping."""

    def __init__(self, get_pid, driver):
        self.get_pid = get_pid
        self.driver = driver
        self.lock = threading.Lock()
        self.users = 0
        self.reader = self.pid = self.ids = self.png = None
        self.status = "IDLE"
        self.published = 0
        self.last = 0.0
        self.discovery = Reacquire()

    def client(self):
        return TextureClient(self)

    def reset(self):
        self.discovery = Reacquire()
        if self.reader:
            self.reader.close()
        self.reader = self.pid = self.ids = self.png = None

    def wait(self, status):
        # Only bridge a transient read gap in the same verified triplet.
        if (self.ids and self.png is not None and status=="WAITING FOR TEXTURES"
                and time.monotonic()-self.last<.24):
            return self.png
        self.png = None
        self.status = status
        return status

    def latest(self):
        """Read while holding the source lock. Never pass a stale or partial set."""
        pid = self.get_pid()
        if pid != self.pid:
            self.reset()
        if not pid:
            return self.wait("WAITING FOR COCKPIT")
        try:
            if not self.reader:
                if getattr(self.driver,"shared_v4",False):
                    self.reader = V4Flight(pid,self.driver)
                else:
                    self.reader = self.driver.Reader(pid)
                self.pid = pid
            header, rows = self.reader.catalog()
            ids = self.discovery.resolve(self.reader, header, rows, self.driver.Unavailable)
            if not ids:
                self.ids = None
                return self.wait("SYNCING INSTRUMENTS" if self.discovery.layout else "CHECK MFD TARGETS")
            if self.ids != ids or not header[22] or header[4:7] != ids:
                self.reader.select(ids)
                self.ids = ids
                return self.wait("SYNCING INSTRUMENTS")
            if header[22] != header[23] or header[7:10] != ids:
                return self.wait("SYNCING INSTRUMENTS")
            images = self.reader.read()
            if images is None:
                if self.png is not None and time.monotonic() - self.last < .35:
                    return self.png
                return self.wait("WAITING FOR TEXTURES")
            if (len(images) != 3 or any(a.shape != (480, 480, 4) for a in images)
                    or (not is_ehsi(images[2]) and
                        not (isinstance(self.reader,V4Flight) and not images[2][:,:,:3].any()))):
                self.discovery = Reacquire()
                self.ids = None
                return self.wait("CHECK EHSI")
            self.png = self.driver.pack(images)
            self.last = time.monotonic()
            self.published += 1
            self.status = "LIVE"
            return self.png
        except self.driver.catalog_api.Unavailable:
            self.reset()
            return self.wait("WAITING FOR TEXTURES")
        except self.driver.Unavailable as exc:
            if str(exc) == "Producer closed":
                self.reset()
            return self.wait("WAITING FOR TEXTURES")
        except (OSError, ValueError):
            self.reset()
            return self.wait("CHECK DIRECT SOURCE")


class TextureClient:
    """Match the existing pull-based InstrumentFeed contract with zero cropping."""
    insets = (0, 0)

    def __init__(self, source):
        self.source = source
        self.previous = None
        self.session = False

    def frame(self):
        with self.source.lock:
            if not self.session:
                self.source.users += 1
                self.session = True
            frame = self.source.latest()
            if isinstance(frame, bytes):
                if frame == self.previous:
                    return "unchanged"
                self.previous = frame
            else:
                self.previous = None
            return frame

    def close(self):
        with self.source.lock:
            if self.session:
                self.session = False
                self.previous = None
                self.source.users -= 1
                if self.source.users == 0:
                    self.source.reset()
                    self.source.wait("IDLE")
