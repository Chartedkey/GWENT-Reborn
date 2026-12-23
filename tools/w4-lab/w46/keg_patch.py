"""Keep the game backend loopback-only. Only the paired launcher talks to DeviceLink."""


def install(platform, root, change):
    lan = root / 'tools/lan-core'
    change(root / 'tools/w45/multi_client.py', [
        ('return dict(session.config, w4=session.owner[2])',
         "return dict(session.config, w4=session.owner[2], w4_anchor=config['player'])")])
    change(lan / 'linked.py', [
        ('class Link:', '''def w4_request(config, body):
    # Profile selection and trust come from enroll(), never from a game request.
    if (not config.get('w4') or type(body) is not dict or
            set(body) != {'op', 'profile', 'account', 'action', 'args'} or
            body['op'] != 'w4.4' or body['profile'] != config['w4'] or
            body['account'] != config['player'] or type(body['args']) is not dict or
            body['action'] not in ('friend', 'bind', 'sync', 'pending', 'buy', 'open', 'choose',
                                   'mill', 'mill_selected', 'mill_spares', 'craft', 'upgrade') or
            (body['action'] == 'bind' and set(body['args']) != {'nickname'})):
        return 403, {}
    try:
        # DeviceLink authorizes the installation owner, even for a second profile.
        return 200, request(dict(config, player=config['w4_anchor']), 'profile', body)
    except Rejected:
        return 403, {}
    except ValueError:
        return 422, {}
    except (OSError, http.client.HTTPException):
        return 503, {}


class Link:'''),
        ('        link=Link()', '''        link=Link()
        if config.get('w4'):
            link.w4 = lambda body: w4_request(config, body)''')])
    change(lan / 'bridge.py', [
        ('                if not 0 < size <= 4096:', '''                if route == "w4" and hasattr(bridge, "w4"):
                    # Run on this HTTP thread, never the presence event loop.
                    if (self.client_address[0] != "127.0.0.1" or "Transfer-Encoding" in self.headers
                            or len(self.headers.get_all("Content-Length", [])) != 1
                            or not 0 < size <= 24_000_000):
                        raise ValueError()
                    self.connection.settimeout(30)
                    code, response = bridge.w4(json.loads(self.rfile.read(size)))
                    self.reply(code, response)
                    return
                if not 0 < size <= 4096:'''),
        ('                output = json.dumps(payload).encode()', '''                self.reply(code, payload)
            except (ValueError, TimeoutError, OSError):
                self.send_error(400)

        def reply(self, code, payload):
            try:
                output = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()''')])
    if platform != 'windows':
        return
    change(root / 'windows/Core/OfflineRuntime.cs', [
        ('        if (transcript.Contains("port",StringComparison.OrdinalIgnoreCase) &&',
         '''        if (transcript.Contains("A session process opened a non-loopback TCP connection.", StringComparison.Ordinal))
            return "Игровое окружение остановлено защитой. Один из процессов открыл сетевое соединение за пределами этого ПК. См. runtime.log.";
        if (transcript.Contains("port",StringComparison.OrdinalIgnoreCase) &&'''),
        ('transcript.Contains("Search worker",StringComparison.OrdinalIgnoreCase)',
         r'System.Text.RegularExpressions.Regex.IsMatch(transcript, @"(?i)\bSearch worker \d+ (?:did not start|exited with)")')])
    change(root / 'windows/Tests/Program.cs', [
        ('    Require(OfflineRuntime.DiagnoseRuntime("Search worker 0 did not start")',
         r'''    Require(OfflineRuntime.DiagnoseRuntime("6 search workers ready\nA session process opened a non-loopback TCP connection.").Contains("защитой"),
        "network guard masked by successful workers");
    Require(!OfflineRuntime.DiagnoseRuntime("1 search worker ready").Contains("ИИ"),
        "successful worker reported as failed");
    Require(OfflineRuntime.DiagnoseRuntime("Search worker 0 did not start")''')])
