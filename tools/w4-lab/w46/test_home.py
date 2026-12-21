"""Exercise the actual staged adapter without sending any traffic to the home network."""
from pathlib import Path
import contextlib
import json
import socket
import ssl
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0,str(Path(sys.argv.pop(1)).resolve()/'tools/lan-core'))
import linked as net

old='192.168.10.11'
new='192.168.10.12'
pin=net.sha256(b'known server').hexdigest()
config=dict(player='42', installation='fixture', address=old, pin=pin, token='never-send-to-a-mismatch')


class Discovery(unittest.TestCase):
    def setUp(self):
        net._recent.clear()
        net._locations.clear()

    def test_packets(self):
        notice=b'RebornServer/1'
        for ip in ['0.0.0.0','192.168.10.255','192.168.11.43','10.1.1.2','127.0.0.1','::1','example.org']:
            self.assertIsNone(net._announcement(old,notice,ip))
        self.assertEqual(net._announcement(old,notice,new),new)
        local=notice+b' '+new.encode('ascii')
        self.assertEqual(net._announcement(old,local,'127.0.0.1'),new)
        self.assertIsNone(net._announcement(old,local,old))
        self.assertIsNone(net._announcement(old,notice+b' malformed',new))

    def test_moved_after_boot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'Device.v1'
            path.write_bytes(b'protected')
            net._remember_store(path,json.dumps(config).encode())
            with patch.object(net,'_verified',side_effect=[TimeoutError(),net.CertificateMismatch(),object()]), \
                 patch.object(net,'_listen',return_value=iter_candidates('192.168.10.13',new)):
                self.assertEqual(net._connect(None,config,'profile')[0],new)
            net._recent.clear()
            self.assertEqual(net._cached(pin,old),new)
            self.assertEqual(path.read_bytes(),b'protected')
            self.assertEqual(config['address'],old)
            with patch.object(net,'_verified',return_value=object()),patch.object(net,'_listen') as discover:
                self.assertEqual(net._connect(None,config,'presence')[0],new)
                self.assertEqual(net._connect(None,config,'enroll')[0],old)
                discover.assert_not_called()

    def test_pin_before_http(self):
        with patch.object(net.socket,'create_connection'),patch.object(net.ssl,'SSLContext') as ctx, \
             patch.object(net,'_listen',return_value=iter_candidates(new)), \
             patch.object(net.http.client,'HTTPSConnection') as http:
            bad=ctx.return_value.wrap_socket.return_value
            bad.getpeercert.return_value=b'impostor'
            with self.assertRaises(net.CertificateMismatch):
                net.request(config,'presence',{})
            http.assert_not_called()
            self.assertEqual(bad.close.call_count,2)
            self.assertNotIn(pin,net._recent)

    def test_no_retry_after_write(self):
        with patch.object(net,'_verified',return_value=MagicMock()) as verify, \
             patch.object(net.http.client,'HTTPSConnection') as http:
            http.return_value.getresponse.side_effect=TimeoutError()
            with self.assertRaises(TimeoutError):
                net.request(config,'profile',{'action':'buy'})
            verify.assert_called_once()
            http.return_value.request.assert_called_once()

    def test_udp_local(self):
        # Destination on loopback only. No LAN broadcasts.
        import time
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sender:
            def send():
                sender.sendto(b'RebornServer/1 '+new.encode(),('127.0.0.1',18767))
            from threading import Timer
            event=Timer(.2,send)
            event.start()
            try:
                with contextlib.closing(net._listen(old,time.monotonic()+3)) as hints:
                    self.assertEqual(next(hints),new)
            finally:
                event.join()


def iter_candidates(*args):
    yield from args


if __name__=='__main__':
    unittest.main(verbosity=2)
