"""Passive IPv4 service hints for already paired launchers. No requests on an unverified socket."""
import ipaddress
import threading

_locations = {}
_recent = {}
_find_lock = threading.Lock()


def _remember_store(path, raw):
    # The protected enrollment remains untouched. A hint is never an identity.
    try:
        config = json.loads(raw)
        pin = config['pin']
        if PIN.fullmatch(pin):
            _locations[pin] = path.with_name('Endpoint-' + sha256(pin.encode()).hexdigest()[:16])
    except (TypeError, KeyError, ValueError):
        pass
    return raw


def _near(original, value):
    try:
        ip = ipaddress.IPv4Address(bind_address(value))
        if (not ip.is_loopback and ip.packed[-1] not in (0, 255)
                and ip.packed[:3] == ipaddress.IPv4Address(original).packed[:3]):
            return str(ip)
    except (TypeError, ValueError):
        pass
    return None


def _cached(pin, original):
    hint = _recent.get(pin)
    if not hint and (path := _locations.get(pin)):
        with suppress(OSError, ValueError):
            physical(path)
            if path.is_file() and path.stat().st_size <= 15:
                hint = path.read_text('ascii')
    return _near(original, hint) if hint else None


def _save_hint(pin, host):
    if _recent.get(pin) == host:
        return
    _recent[pin] = host
    path = _locations.get(pin)
    if not path:
        return
    with suppress(OSError, ValueError):
        physical(path)
        temp = path.with_name(str(uuid4()))
        try:
            with temp.open('xb') as f:
                f.write(host.encode('ascii'))
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def _announcement(original, packet, sender):
    if sender == '127.0.0.1' and packet.startswith(b'RebornServer/1 '):
        with suppress(UnicodeDecodeError):
            return _near(original, packet[len(b'RebornServer/1 '):].decode('ascii'))
    elif packet == b'RebornServer/1':
        return _near(original, sender)
    return None


def _listen(original, until):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(('', 18767))
        seen = set()
        for _ in range(64):
            remaining = until - time.monotonic()
            if remaining <= 0:
                return
            receiver.settimeout(remaining)
            try:
                packet, (sender, _) = receiver.recvfrom(64)
            except TimeoutError:
                return
            hint = _announcement(original, packet, sender)
            if hint and hint not in seen:
                seen.add(hint)
                yield hint
                if len(seen) == 4:
                    return


def _verified(ctx, host, pin, timeout):
    with socket.create_connection((host, 18766), timeout=timeout) as sock:
        tls = ctx.wrap_socket(sock, server_hostname='reborn-server.invalid')
        try:
            if not hmac.compare_digest(pin, sha256(tls.getpeercert(True)).hexdigest()):
                raise CertificateMismatch()
            tls.settimeout(4)
            return tls
        except BaseException:
            tls.close()
            raise


def _connect(ctx, config, op):
    original = bind_address(config['address'])
    pin = config['pin']
    if original == '127.0.0.1' or op in ('enroll', 'check') or not config.get('installation'):
        return original, _verified(ctx, original, pin, 4)
    if not PIN.fullmatch(pin):
        raise CertificateMismatch()
    mismatch = False
    tried = set()
    def attempt(host, timeout):
        nonlocal mismatch
        tried.add(host)
        try:
            tls = _verified(ctx, host, pin, timeout)
        except CertificateMismatch:
            mismatch = True
        except OSError:
            pass
        else:
            _save_hint(pin, host)
            return host, tls
    first = _cached(pin, original) or original
    result = attempt(first, 1.5)
    if result:
        return result
    # Recovery ends before writing any HTTP bytes. Never replay a command.
    deadline = time.monotonic() + 5.5
    if _find_lock.acquire(timeout=4.5):
        try:
            for host in (_cached(pin, original), original):
                if host and host not in tried and (result := attempt(host, 1)):
                    return result
            with suppress(OSError), closing(_listen(original, deadline)) as candidates:
                for host in candidates:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    if host not in tried and (result := attempt(host, min(remaining, 1))):
                        return result
        finally:
            _find_lock.release()
    if mismatch:
        raise CertificateMismatch()
    raise OSError('Waiting for paired Reborn Server')
