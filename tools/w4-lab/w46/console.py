"""Portable pilot manager. Never controls, migrates or stops a Windows service."""
from pathlib import Path
import json
import subprocess
import sys
from datetime import datetime

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import cold

STATE = BASE / 'host/W45-TestOnly'


def serve(probe):
    with subprocess.Popen([str(BASE / 'host/Test.exe'), sys.executable,
                           str(BASE / 'tools/w4-lab/multi_core.py')],
                          cwd=BASE, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding='utf8') as proc:
        def command(op, value=''):
            proc.stdin.write(json.dumps(dict(op=op, value=value)) + '\n')
            proc.stdin.flush()
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError('Сервер не запустился. Проверьте порты 18765 и 18766.')
            response = json.loads(line)
            if not response['ok']:
                print('Операция отклонена.')
                return {}
            return response['result']

        try:
            while True:
                state = command('status')
                if not state or state['damaged']:
                    raise ValueError('Нужна проверка данных сервера.')
                if probe:
                    return
                print('\nW4.6 ·', state['address'] if state['active'] else 'Подключения отключены')
                print('Устройств', len(state['devices']))
                pending = state.get('pending')
                if pending:
                    print('Запрос', pending['name'], pending['nickname'], pending['id'][:16].upper())
                print('1 · Включить   2 · Пригласить   3 · Одобрить с синхронизацией')
                action = input('4 · Отключить   Enter · Обновить   0 · Остановить и создать копию\n> ').strip()
                if action == '0':
                    break
                if action == '1':
                    print('Доступные адреса', ', '.join(state['addresses']))
                    command('enable', input('IPv4 сервера > ').strip())
                elif action == '2':
                    print(command('invite').get('card') or 'Проверьте адрес и число устройств.')
                elif action == '3' and pending:
                    if input('Введите код с экрана лаунчера > ').strip().lower() == pending['id'][:16]:
                        if command('approve', pending['id']):
                            command('sync-on', pending['id'])
                    else:
                        print('Код не совпадает.')
                elif action == '4':
                    command('disable')
        finally:
            proc.stdin.close()
            if proc.wait(timeout=60) != 0:
                raise RuntimeError('Проверьте журнал тестового сервера.')


def main():
    if len(sys.argv) == 3 and sys.argv[1] == 'restore':
        print('Восстановлено профилей', cold.transfer(Path(sys.argv[2]), STATE, restore=True))
        return
    probe = sys.argv[1:] == ['probe']
    serve(probe)
    if not probe and (STATE / 'devices-v1.pfx').exists():
        folder = BASE / 'Backups'
        folder.mkdir(exist_ok=True)
        target = folder / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        print('Профилей в копии', cold.backup(STATE, target), target)


if __name__ == '__main__':
    main()
