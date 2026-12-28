"""Register the current Python interpreter and project for Firefox on Windows."""
import json
import sys
from pathlib import Path
import winreg

root = Path(__file__).resolve().parent
folder = root / '.native'
folder.mkdir(exist_ok=True)

launcher = folder / 'run.cmd'
lines = [
    '@echo off',
    'chcp 65001 >nul',
    'cd /d "%~dp0.."',
]
lines.append(f'"{sys.executable}" -u -m backend.native')
launcher.write_bytes(('\r\n'.join(lines) + '\r\n').encode('utf-8'))

name = 'neuroguard.local'
manifest = folder / (name + '.json')
manifest.write_text(json.dumps({
    'name': name, 'description': 'NeuroGuard local engine', 'type': 'stdio',
    'path': str(launcher), 'allowed_extensions': ['neuroguard-ff@local.dev'],
}, indent=2), encoding='utf8')
with winreg.CreateKey(winreg.HKEY_CURRENT_USER, 'Software\\Mozilla\\NativeMessagingHosts\\' + name) as key:
    winreg.SetValueEx(key, '', 0, winreg.REG_SZ, str(manifest))
print('Firefox Native Messaging:', manifest)
